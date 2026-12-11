"""Table tests for belt/call_names.py, what a call calls (#1542, #1499).

Each row parses a few lines in this process and reads the names their
imports bind (`aliases`) or how a call's target is spelled
(`qualifier`).
"""

import ast

import pytest

from belt import call_names


@pytest.mark.parametrize(
    ("source", "bound"),
    [
        pytest.param("import subprocess", {"subprocess": "subprocess"}, id="plain"),
        pytest.param("import subprocess as sp", {"sp": "subprocess"}, id="as"),
        pytest.param(
            "import xml.etree.ElementTree", {"xml": "xml"}, id="dotted binds its top"
        ),
        pytest.param(
            "from subprocess import run as go", {"go": "subprocess.run"}, id="from as"
        ),
        pytest.param("from . import x", {}, id="relative binds nothing"),
    ],
)
def test_what_an_import_binds(source: str, bound: dict[str, str]) -> None:
    """Each import form binds the name the file then writes."""
    assert call_names.aliases(ast.parse(source)) == bound
