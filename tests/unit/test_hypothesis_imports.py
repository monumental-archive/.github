"""Fixed rows for `hypothesis_imports.importers` (#1332, #1548, #2191).

Each row writes modules into a fresh directory and calls `importers` in
this process, reading what it names. The module sources are strings: this
file imports no Hypothesis, which is what `importers` looks for.
`prop_hypothesis_imports.py` holds the properties over generated
modules.
"""

from typing import TYPE_CHECKING

import pytest

from belt import hypothesis_imports

if TYPE_CHECKING:
    from pathlib import Path


def judged(tmp_path: Path, *extra: str, **modules: str) -> list[str]:
    """Write each module as `<name>.py` and name the importers among them.

    Returns:
        What `importers` named, each path relative to `tmp_path`.

    """
    paths = list(extra)
    for name, text in modules.items():
        path = tmp_path / f"{name}.py"
        path.write_text(text)
        paths.append(str(path))
    named = hypothesis_imports.importers(paths)
    return [line.removeprefix(f"{tmp_path}/") for line in named]


@pytest.mark.parametrize(
    "source",
    [
        "import hypothesis\n",
        "import os, hypothesis.strategies as st\n",
        "from hypothesis import given\n",
        (
            "def f():\n    try:\n        from hypothesis.strategies import text\n"
            "    except ImportError:\n        pass\n"
        ),
    ],
    ids=["import", "dotted in a list", "from", "inside a try in a function"],
)
def test_an_absolute_import_anywhere_is_an_importer(
    source: str, tmp_path: Path
) -> None:
    """Top level, a list, a function or a `try`: each is named."""
    assert judged(tmp_path, module=source) == ["module.py"]


@pytest.mark.parametrize(
    "source",
    [
        'SOURCE = "import hypothesis"\n',
        "import hypothesis_x\nimport hypothesisx\n",
        "from . import hypothesis\n",
        "from .hypothesis import given\n",
        "import os\n",
    ],
    ids=["a string", "lookalike names", "relative", "relative module", "other"],
)
def test_a_lookalike_is_no_importer(source: str, tmp_path: Path) -> None:
    """Hypothesis in a string, a lookalike or a relative import is not named."""
    assert judged(tmp_path, module=source) == []


def test_an_unreadable_file_is_named_with_its_reason(tmp_path: Path) -> None:
    """A file that does not parse, or is not there, cannot be cleared."""
    missing = tmp_path / "gone.py"
    lines = judged(tmp_path, str(missing), broken="def (:\n")
    assert [line.partition(" ")[0] for line in lines] == ["gone.py", "broken.py"]
    assert lines[0].startswith("gone.py (could not be read: [Errno 2]")
    assert (
        lines[1] == "broken.py (could not be read: invalid syntax (broken.py, line 1))"
    )


def test_a_file_not_utf8_is_named_with_the_refusal(tmp_path: Path) -> None:
    """Bytes that are not UTF-8 are named with decoded's refusal."""
    path = tmp_path / "bad.py"
    path.write_bytes(b"x = 1\n\xff\n")
    assert judged(tmp_path, str(path)) == [
        "bad.py (could not be read: not UTF-8: byte 6 cannot be decoded)"
    ]


def test_no_file_names_nothing(tmp_path: Path) -> None:
    """No file given is no importer."""
    assert judged(tmp_path) == []


@pytest.mark.parametrize(
    ("deep", "why"),
    [
        pytest.param("-" * 20_000 + "1", "Parser stack overflowed", id="parser"),
        pytest.param("x = a" + ".a" * 400_000, "Stack overflow", id="tree"),
    ],
)
def test_a_file_nested_past_the_parser_is_named(
    deep: str, why: str, tmp_path: Path
) -> None:
    """Neither stack's end is a `SyntaxError` (#3658)."""
    (line,) = judged(tmp_path, deep=deep)
    assert line.startswith(f"deep.py (could not be read: {why}")
