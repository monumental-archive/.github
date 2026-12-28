"""Have one of the belt's lazy tools installed, for a job that caches it (#3611).

    belt lazy-tool <name>

`lazy_tools.tool` in a step of its own. A command that starts such a tool has
it installed itself; ci.yml's `go-mutants-build` and `rust-mutants-build`
build one so that the runners after them restore it, and start none before
the cache is saved.

Exit 0 with the tool's path, there already or built; 1 with the refusal where
it cannot be had; 2 on a usage error, a name that is none of them included.
"""

import argparse

from belt import lazy_tools


class Args(argparse.Namespace):
    """The one argument, typed as parsed."""

    name: str


def main(argv: list[str]) -> int:
    """Find the tool, or have it installed.

    Returns:
        0.

    """
    parser = argparse.ArgumentParser(
        prog="belt lazy-tool", description=__doc__.splitlines()[0]
    )
    parser.add_argument("name", choices=lazy_tools.TOOLS, help="its command")
    name = parser.parse_args(argv, namespace=Args()).name
    print(f"lazy-tool: {name}: {lazy_tools.tool(name)}")
    return 0
