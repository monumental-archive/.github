"""`lint:test-adoption` over the canon, and its table held to the legs (#1910).

The task's own file runs, as mise runs it, over the canon's own tracked
tree: the wiring. The table is held to the legs: each mutation leg's
guard (its `SETUP` or `ADOPTION` constant, read from its source) names
the file that adopts it, and the table must name the same one. A
planted copy of the legs' texts, in memory, with one name changed is
red by name. The command's rows are tests/unit/test_testing_adoption.py's.
"""

import re
import subprocess
from typing import TYPE_CHECKING

from belt import testing_adoption
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

# Every leg is a belt command, naming its adoption file in a constant.
SETUP = re.compile(r'^(?:SETUP|ADOPTION) = "([^"]+)"$', re.MULTILINE)


def guarded(text: str) -> str | None:
    """Read the file a mutation leg's guard skips without.

    Returns:
        The value of the leg's `SETUP` or `ADOPTION` constant, or None
        when the leg has none.

    """
    setup = SETUP.search(text)
    return setup.group(1) if setup is not None else None


def legs() -> dict[str, str]:
    """Read each mutation leg the table names, from this belt.

    Returns:
        Each leg's file name and text.

    """
    return {
        language.leg: (repo_support.PACKAGE / language.leg).read_text()
        for language in testing_adoption.LANGUAGES
    }


def drift(texts: dict[str, str]) -> list[str]:
    """Compare the table against the legs' texts.

    Returns:
        One line per language whose leg guards on another file.

    """
    lines = []
    for language in testing_adoption.LANGUAGES:
        leg = guarded(texts[language.leg])
        if leg != language.mutation:
            lines.append(
                f"{language.name}: the table names {language.mutation},"
                f" {language.leg} guards on {leg}"
            )
    return lines


def test_the_canon_tree_is_green(
    tmp_path: Path, env: support.Env, task_run: repo_support.TaskRunner
) -> None:
    """The canon's own tracked tree passes."""
    as_mise = task_run("lint:test-adoption")
    done = subprocess.run(
        as_mise.argv,
        cwd=repo_support.CANON,
        env=env(tmp_path / "home", ORG_BELT_DIR=str(repo_support.MISE)) | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == "lint:test-adoption: ok (Python adopted)\n"


# The table names the file each mutation leg guards on.
def test_the_table_matches_the_legs() -> None:
    """Every leg's guard names the table's file."""
    assert drift(legs()) == []


def test_a_renamed_leg_file_is_red_by_name() -> None:
    """A planted copy whose Go leg guards on another file drifts, named."""
    texts = legs()
    text = texts["mutants_go.py"]
    planted = text.replace('ADOPTION = ".gomuignore"', 'ADOPTION = ".gomutants"')
    assert text != planted
    texts["mutants_go.py"] = planted
    assert drift(texts) == [
        "Go: the table names .gomuignore, mutants_go.py guards on .gomutants"
    ]


def test_a_leg_without_a_guard_is_red() -> None:
    """A leg that lost its guard reads as no file, not as agreement."""
    texts = legs()
    text = texts["mutants_rust.py"]
    unguarded = text.replace('ADOPTION = ".cargo/mutants.toml"', "")
    assert text != unguarded
    texts["mutants_rust.py"] = unguarded
    assert drift(texts) == [
        "Rust: the table names .cargo/mutants.toml, mutants_rust.py guards on None"
    ]
