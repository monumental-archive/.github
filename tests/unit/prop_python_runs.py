"""python_runs.py's reading of a helper, on helpers nobody wrote down.

The properties of `test_python_runs.py`'s fixed rows (#3658):

- Invariance (V): over a helper drawn from statements that start a tool,
  look one up, hand a task to a process or import a module, and from ones
  that only say a tool's name, `python_code` names exactly the tools and
  the modules, and the strings the process calls are handed, wherever the
  statements sit.
- Refusal (R): any other text is read or refused by the helper's name,
  however deep it nests, never a traceback.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import ast
from typing import override

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, python_runs

TOOL = st.sampled_from(["git", "cargo", "shfmt", "go"])
SUB = st.sampled_from(["llvm-cov", "fmt", "x9"])
# A second word that names no plugin.
OTHER_SUB = st.sampled_from(["--version", "Fmt", "a b", ""])
NOT_A_WORD = st.sampled_from(["", "two words", " git", "git\n"])
HEAD = (
    "import subprocess as sp",
    "import shutil",
    "from belt import pinned",
    "from subprocess import run as go",
    "BOUND = 'jq'",
    "OTHER = LATER = 'b'",
)
ALWAYS = {"subprocess", "shutil", "belt"}


class Said:
    """A statement, the commands it runs and the strings a process is given."""

    def __init__(
        self, text: str, commands: tuple[str, ...] = (), strings: tuple[str, ...] = ()
    ) -> None:
        """Hold the three."""
        self.text = text
        self.commands = commands
        self.strings = strings

    @override
    def __repr__(self) -> str:
        """Show the statement, for Hypothesis's report of a failing example."""
        return f"Said({self.text!r}, {self.commands!r}, {self.strings!r})"


def started(tool: str, sub: str, *, plugin: bool) -> Said:
    """Write a process call whose list is headed by a tool and a second word.

    Returns:
        It, cargo's plugin among its commands where the word names one.

    """
    named = (tool, f"cargo-{sub}") if plugin and tool == "cargo" else (tool,)
    return Said(f"sp.run([{tool!r}, {sub!r}])", named, (tool, sub))


STATEMENT = st.one_of(
    st.builds(started, TOOL, SUB, plugin=st.just(value=True)),
    st.builds(started, TOOL, OTHER_SUB, plugin=st.just(value=False)),
    TOOL.map(lambda tool: Said(f"x = ({tool!r}, y)", (tool,))),
    TOOL.map(lambda tool: Said(f"x = [pinned.toolchain({tool!r}), y]", (tool,))),
    TOOL.map(lambda tool: Said(f"shutil.which({tool!r})", (tool,))),
    TOOL.map(
        lambda tool: Said(f"go('{tool} -x', shell=True)", (tool,), (f"{tool} -x",))
    ),
    TOOL.map(lambda tool: Said(f"sp.check_output(args=f({tool!r}))", (), (tool,))),
    NOT_A_WORD.map(lambda text: Said(f"x = [{text!r}, y]")),
    TOOL.map(lambda tool: Said(f"x = {tool!r}  # sp.run([{tool!r}])")),
    TOOL.map(lambda tool: Said(f"other.run({tool!r})")),
    st.sampled_from([
        Said("x = [BOUND]", ("jq",)),
        Said("sp.run(BOUND)", ("jq",)),
        Said("x = [OTHER, y]"),
        Said("x = [], ()"),
        Said("sp.run()"),
        Said("sp.run('')", (), ("",)),
        Said("shutil.which()"),
        Said("import a.b, c as d", ("a", "c")),
        Said("from e.f import g", ("e",)),
        Said("from . import h"),
        Said("from .i import j"),
    ]),
)


@given(statements=st.lists(STATEMENT, max_size=6), nested=st.booleans())
@example(statements=[started("cargo", "llvm-cov", plugin=True)], nested=False)
def test_exactly_what_a_helper_runs(*, statements: list[Said], nested: bool) -> None:
    """Its shapes say so, and a mention does not."""
    lead = "    " if nested else ""
    body = [f"{lead}{each.text}" for each in statements]
    text = "\n".join([*HEAD, *(["def f(y):", "    pass"] if nested else []), *body])
    found = python_runs.python_code(text, "h.py")
    assert found.commands == ALWAYS.union(*(each.commands for each in statements))
    assert found.tasks == [said for each in statements for said in each.strings]


# Python-shaped text, any text, and code nested past each of Python's stacks.
TEXT = st.one_of(
    st.text(alphabet="ab=[]()'\".,:# \n\0", max_size=40),
    st.text(st.characters(codec="utf-8"), max_size=20),
    st.integers(1, 20_000).map(lambda depth: "-" * depth + "1"),
    st.integers(1, 400_000).map(lambda depth: "x = a" + ".a" * depth),
)


@given(TEXT)
@example("-" * 20_000 + "1")
@example("x = a" + ".a" * 400_000)
def test_any_text_is_read_or_refused_by_name(text: str) -> None:
    """The refusal opens with the helper's name."""
    try:
        ast.parse(text)
    except python_runs.UNPARSED:
        with pytest.raises(decoded.UndecodableError, match=r"^h\.py: "):
            python_runs.python_code(text, "h.py")
    else:
        python_runs.python_code(text, "h.py")
