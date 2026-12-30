"""Rows for belt/python_runs.py, the reader of what a helper runs (#2037).

tests/repo/release/test_job_installs.py reads helpers through it, and
holds its readings against the real tree. These hold the shapes that
tree does not plant, in process.
"""

import ast

import pytest

from belt import decoded, python_runs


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
            'PYTEST = "pytest"\nX = [PYTEST, "-q"]\n',
            {"pytest"},
            id="a list headed by a constant",
        ),
        pytest.param(
            'SUB = "llvm-cov"\nX = ["cargo", SUB]\n',
            {"cargo", "cargo-llvm-cov"},
            id="a subcommand in a constant",
        ),
        pytest.param('X = ["cargo", sub]\n', {"cargo"}, id="a computed subcommand"),
        pytest.param('X = ["cargo"]\n', {"cargo"}, id="one word"),
        pytest.param('X = [cargo, "fmt"]\n', set[str](), id="a computed command"),
        pytest.param("X = []\nY = ()\n", set[str](), id="empty"),
        pytest.param('X = ["two words", "b"]\n', set[str](), id="prose"),
        pytest.param('X = [" git", "b"]\n', set[str](), id="a padded word"),
        pytest.param('X = ["", "b"]\n', set[str](), id="an empty string"),
        pytest.param(
            'import shutil\nX = ["git"]\nshutil.which("jq")\n',
            {"git", "jq"},
            id="a lookup",
        ),
        pytest.param(
            'import shutil\nJQ = "jq"\nshutil.which(JQ)\n',
            {"jq"},
            id="a lookup of a constant",
        ),
        pytest.param(
            'from belt import pinned\nX = [pinned.tool("gh"), "api"]\n',
            {"gh"},
            id="a lookup of a tool the belt pins",
        ),
        pytest.param(
            'from belt import pinned\nX = pinned.missing("gh")\n',
            {"gh"},
            id="a lookup that collects its refusal",
        ),
        pytest.param(
            'from belt import pinned\nX = [pinned.toolchain("cargo"), "llvm-cov"]\n',
            {"cargo", "cargo-llvm-cov"},
            id="a plugin of a looked-up cargo",
        ),
        pytest.param(
            'from belt import pinned\nX = [pinned.toolchain("go"), "tool"]\n',
            {"go"},
            id="another toolchain has no plugin",
        ),
        pytest.param(
            'from belt import pinned\nX = [pinned.toolchain(name), "tool"]\n',
            set[str](),
            id="a computed toolchain",
        ),
        pytest.param(
            'import shutil\nshutil.which("jq x")\n',
            set[str](),
            id="a lookup of prose",
        ),
        pytest.param(
            "import shutil\nshutil.which(name)\n",
            set[str](),
            id="a computed lookup",
        ),
        pytest.param(
            'import subprocess\nsubprocess.run("jq . x", shell=True)\n',
            {"jq"},
            id="a string a subprocess call runs",
        ),
        pytest.param(
            'import subprocess\nJQ = "jq . x"\nsubprocess.run(JQ, shell=True)\n',
            {"jq"},
            id="a constant a subprocess call runs",
        ),
        pytest.param(
            "import subprocess\nsubprocess.run(argv)\nsubprocess.run()\n",
            set[str](),
            id="a computed argv",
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


def test_a_helper_reads_as_its_calls_its_imports_and_its_strings() -> None:
    """`commands` holds the tools and the imports, `tasks` every string."""
    helper = (
        'import subprocess\nimport ruff.api\nsubprocess.run(["mise", "run", "a:b"])\n'
    )
    assert python_runs.python_code(helper, "helper.py") == python_runs.Runs(
        commands={"mise", "ruff", "subprocess"}, tasks=["mise", "run", "a:b"]
    )


@pytest.mark.parametrize(
    "deep", ["-" * 20_000 + "1", "x = a" + ".a" * 400_000], ids=["parser", "tree"]
)
def test_a_helper_nested_past_the_parser_is_refused_by_name(deep: str) -> None:
    """Neither stack's end is a `SyntaxError` (#3658)."""
    with pytest.raises(
        decoded.UndecodableError, match=r"^helper\.py: the parser cannot read it \("
    ):
        python_runs.python_code(deep, "helper.py")
