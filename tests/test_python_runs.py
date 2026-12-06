"""Rows for belt/python_runs.py, the reader of what a helper runs (#2037).

The two laws that read helpers through it (tests/test_gate_tools.py and
tests/release/test_job_installs.py) hold its readings against the real
tree. These hold the shapes those trees do not plant, in process.
"""

import ast

import pytest

from belt import python_runs


def calls(helper: str) -> set[str]:
    """Read the tools one planted helper calls.

    Returns:
        The commands `calls` names.

    """
    return python_runs.calls(ast.parse(helper))


@pytest.mark.parametrize(
    ("helper", "expected"),
    [
        pytest.param(
            'X = ["cargo", "llvm-cov"]\n',
            {"cargo", "cargo-llvm-cov"},
            id="two words",
        ),
        pytest.param(
            'from belt import tool_python\nPYTEST = "pytest"\n'
            'tool_python.check("t", PYTEST)\n',
            {"pytest"},
            id="a venv check by a constant",
        ),
        pytest.param(
            "import shutil\nX = 1\n\n\ndef which(name):\n"
            "    return shutil.which(name)\n\n\nwhich('shellcheck')\n",
            {"shellcheck"},
            id="a module function that looks up its parameter",
        ),
        pytest.param(
            "import shutil\n\n\ndef find(name):\n"
            "    return shutil.which('git')\n\n\nfind('shellcheck')\n",
            {"git"},
            id="a function that looks up something else",
        ),
        pytest.param(
            "import shutil\n\n\ndef find(name):\n"
            "    return shutil.what(name)\n\n\nfind('shellcheck')\n",
            set[str](),
            id="a function that looks nothing up",
        ),
    ],
)
def test_a_tool_is_read_from_its_shape(helper: str, expected: set[str]) -> None:
    """Each shape names its command, and only its command."""
    assert expected == calls(helper)


def test_a_finder_is_named_once_for_each_function() -> None:
    """A module function that hands its parameter to `shutil.which`."""
    tree = ast.parse(
        "import shutil\nX = 1\n\n\ndef which(name):\n    return shutil.which(name)\n"
    )
    assert python_runs.finders(tree) == python_runs.LOOKUPS | {"which"}


@pytest.mark.parametrize(
    ("helper", "expected"),
    [
        pytest.param("import a.b\nimport c\n", {"a", "c"}, id="two statements"),
        pytest.param("from d.e import f\n", {"d"}, id="from a dotted module"),
        pytest.param("from . import g\n", set[str](), id="relative"),
    ],
)
def test_each_import_names_its_top_module(helper: str, expected: set[str]) -> None:
    """Every absolute import, at its first dotted part."""
    assert expected == python_runs.imports(ast.parse(helper))


def test_a_script_named_by_a_constant_is_read() -> None:
    """`script(home, NAME)` reads NAME's string, as a literal reads."""
    helper = (
        "from belt import belt_scripts\nNAME = 'x.sh'\nbelt_scripts.script('.', NAME)\n"
    )
    assert python_runs.scripts(ast.parse(helper)) == ["x.sh"]


def test_a_helper_the_parser_cannot_read_is_refused_by_name() -> None:
    """With no name given, the refusal names `a helper`."""
    with pytest.raises(ValueError, match=r"^a helper: the parser cannot read it \("):
        python_runs.python_code("x = (\n")
