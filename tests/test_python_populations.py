"""python-populations: a file's interpreter, read from its path (#2229).

Each row calls the command in process over a list of tracked names, as
python-types.sh hands it, and reads both populations it prints.
"""

import pytest

from belt import python_populations
from tests import support


def split(
    files: list[str], capsys: pytest.CaptureFixture[str]
) -> tuple[list[str], list[str]]:
    """Ask the command for each population of the same files.

    Returns:
        The venv's files, then `python3`'s, each in the order given.

    """
    found: list[list[str]] = []
    for name in python_populations.POPULATIONS:
        assert python_populations.main([name, *files]) == 0
        written = capsys.readouterr()
        assert not written.err
        assert written.out.endswith("\0") or not written.out
        found.append(written.out.split("\0")[:-1])
    venv, python3 = found
    return venv, python3


@pytest.mark.parametrize(
    "name",
    ["test_a.py", "lib/test_a.py", "prop_a.py", "lib/prop_a.py", "lib/conftest.py"],
)
def test_a_test_a_property_and_a_conftest_are_the_venvs(
    name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The first form: the file's own name."""
    assert split(["tool.py", name], capsys) == ([name], ["tool.py"])


def test_a_file_in_or_under_a_conftest_directory_is_the_venvs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The second form: a tracked `conftest.py` claims its directory's tree."""
    files = [
        "tests/conftest.py",
        "tests/support.py",
        "tests/data/build.py",
        "tool.py",
        "other/helper.py",
    ]
    assert split(files, capsys) == (
        ["tests/conftest.py", "tests/support.py", "tests/data/build.py"],
        ["tool.py", "other/helper.py"],
    )


def test_a_file_under_a_testing_package_is_the_venvs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The third form: a package named `testing`, at any depth."""
    files = [
        "belt/__init__.py",
        "belt/launcher.py",
        "belt/testing/__init__.py",
        "belt/testing/typed_pytest.py",
        "belt/testing/deeper/runner.py",
    ]
    assert split(files, capsys) == (
        [
            "belt/testing/__init__.py",
            "belt/testing/typed_pytest.py",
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
def test_a_file_no_form_names_is_python3s(
    files: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    """A file matching none of the three forms runs on `python3`."""
    venv, python3 = split(files, capsys)
    assert python3 == [f for f in files if f != "conftest.py"]
    assert venv == [f for f in files if f == "conftest.py"]


def test_a_name_with_a_newline_is_one_entry(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Each file is ended by a NUL, so a newline in a name splits nothing."""
    assert split(["a\nb.py", "test_c\nd.py"], capsys) == (
        ["test_c\nd.py"],
        ["a\nb.py"],
    )


def test_no_file_or_an_unknown_population_is_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No file, or a population with no name: argparse's 2 for each."""
    for argv in (["venv"], ["pip", "a.py"]):
        with pytest.raises(SystemExit) as ended:
            python_populations.main(argv)
        assert ended.value.code == support.USAGE
        assert capsys.readouterr().err.startswith("usage: belt python-populations ")
