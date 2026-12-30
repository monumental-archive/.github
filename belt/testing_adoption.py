"""A repository that ships a measured language tracks its adoption files (#1910).

Mutation testing and the coverage floor are adopted by a tracked file,
and a leg that is not adopted skips clean, by name. Opt-in by file made
absence green, so a repository could ship a language with no mutation
run and no floor. This closes that door: for each language the belt
measures, a repository that ships it must adopt that language's
mutation leg and track a `.coverage-floor`.

THE LEG ANSWERS FOR ITSELF (#2895). Each row of `LANGUAGES` names its
mutation command's first step, `adoption`, which returns what the leg
works on, or the `Skip` it would print (belt/skipped.py). A shipped
language whose leg would skip is a finding in the leg's own words, and
a leg that refuses its configuration is that refusal, so the rule and
the leg cannot disagree. What else an adoption file must contain stays
the leg's business.

The tree says what a repository ships, by file name alone (no file is
opened), from the names the belt already keys on:

- Rust: a `Cargo.toml` at any depth, outside `vendor/` and `fuzz/`
  (the fuzz harness is the fuzz targets', not a shipped crate).
- Go: `go.mod` at the root.
- Python: a `*.py` outside `vendor/` whose name is not `test_*.py`,
  `prop_*.py` or `conftest.py`.
- TypeScript: a `*.ts`, `*.tsx`, `*.mts` or `*.cts` outside `vendor/`
  that is not a declaration (`*.d.ts`, and its `.d.mts`/`.d.cts`
  siblings), `*.test.*` or `*.spec.*`.

Usage: `belt testing-adoption`, from the repository's root, which reads
the tracked files itself. Exits 0 when every shipped language is
adopted, and skips when none is shipped; else a refusal per leg not
adopted and one for a missing floor, together, status 1.
"""

import argparse
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from belt import (
    findings,
    mutants_python,
    mutants_typescript,
    mutation_tools,
    tracked,
    workflow_command,
)
from belt.skipped import Skip, skipped

if TYPE_CHECKING:
    from collections.abc import Callable

NAME = "lint:test-adoption"
FLOOR = ".coverage-floor"
MUTATION_REMEDY = (
    "tracking it adopts the leg; docs/tooling-verdicts.md says what it holds"
)
FLOOR_REMEDY = "mise run coverage:adopt writes it"
VENDOR = "vendor/"
FUZZ = "fuzz/"
TS_SUFFIXES = (".ts", ".tsx", ".mts", ".cts")
TS_DECLARATIONS = (".d.ts", ".d.mts", ".d.cts")


def _rust(path: str) -> bool:
    """Say whether a tracked path makes the repository ship Rust.

    Returns:
        True for a `Cargo.toml` outside `vendor/` and `fuzz/`.

    """
    return (
        PurePosixPath(path).name == "Cargo.toml"
        and not path.startswith(VENDOR)
        and not path.startswith(FUZZ)
    )


def _go(path: str) -> bool:
    """Say whether a tracked path makes the repository ship Go.

    Returns:
        True for `go.mod` at the root.

    """
    return path == "go.mod"


def _python(path: str) -> bool:
    """Say whether a tracked path makes the repository ship Python.

    Returns:
        True for a `*.py` outside `vendor/` that is not a test, a
        property or a `conftest.py`.

    """
    name = PurePosixPath(path).name
    return (
        name.endswith(".py")
        and not path.startswith(VENDOR)
        and not name.startswith(("test_", "prop_"))
        and name != "conftest.py"
    )


def _typescript(path: str) -> bool:
    """Say whether a tracked path makes the repository ship TypeScript.

    Returns:
        True for a TypeScript source outside `vendor/` that is neither a
        declaration nor a test or spec file.

    """
    name = PurePosixPath(path).name
    return (
        name.endswith(TS_SUFFIXES)
        and not name.endswith(TS_DECLARATIONS)
        and ".test." not in name
        and ".spec." not in name
        and not path.startswith(VENDOR)
    )


def _shallowest(path: str) -> tuple[int, str]:
    """Order paths by depth, then by name.

    Returns:
        The sort key: the path's `/` count, then the path.

    """
    return path.count("/"), path


@dataclass(frozen=True)
class Language:
    """One measured language: what ships it, and its mutation leg's first step."""

    name: str
    ships: Callable[[str], bool]
    adoption: Callable[[], object]


LANGUAGES = (
    Language("Rust", _rust, mutation_tools.CARGO_MUTANTS.adoption),
    Language("Go", _go, mutation_tools.GOMU.adoption),
    Language("Python", _python, mutants_python.adoption),
    Language("TypeScript", _typescript, mutants_typescript.adoption),
)


def shipped(paths: list[str]) -> list[tuple[Language, str]]:
    """Name each measured language the tree ships, with one file that ships it.

    The file shown is the shallowest, then the first by name, so a root
    `Cargo.toml` is named over a member crate's.

    Returns:
        (language, file) pairs, in `LANGUAGES` order.

    """
    found: list[tuple[Language, str]] = []
    for language in LANGUAGES:
        hits = [path for path in paths if language.ships(path)]
        if hits:
            found.append((language, min(hits, key=_shallowest)))
    return found


def unadopted(
    ships: list[tuple[Language, str]],
) -> list[findings.RefusedError | ExceptionGroup[findings.RefusedError]]:
    """Refuse each shipped language's leg that would skip, and a missing floor.

    A leg that refuses its own configuration is refused in its words,
    and the languages after it are still asked (#2500).

    Returns:
        One refusal per leg, in `LANGUAGES` order, then the floor's
        once, naming every language that owes it.

    """
    refused: list[findings.RefusedError | ExceptionGroup[findings.RefusedError]] = []
    for language, where in ships:
        try:
            answer = language.adoption()
        except* findings.RefusedError as group:
            refused.append(group)
        else:
            if isinstance(answer, Skip):
                refused.append(
                    findings.RefusedError(
                        f"ships {language.name} ({where}) but {answer.why}"
                        f" — {MUTATION_REMEDY}"
                    )
                )
    if not tracked.has(FLOOR):
        owing = ", ".join(f"{language.name} ({where})" for language, where in ships)
        refused.append(
            findings.RefusedError(
                f"ships {owing} but tracks no {FLOOR} — {FLOOR_REMEDY}"
            )
        )
    return refused


def main(argv: list[str]) -> int:
    """Judge the tracked tree.

    Returns:
        0 when every shipped language is adopted, or none is shipped.

    Raises:
        ExceptionGroup: each refusal, a `findings.RefusedError`.

    """
    argparse.ArgumentParser(
        prog="belt testing-adoption", description="Judge the tracked tree"
    ).parse_args(argv)
    ships = shipped(tracked.tracked())
    if not ships:
        return skipped("ships none of Rust, Go, Python, TypeScript")
    refused = unadopted(ships)
    if refused:
        raise ExceptionGroup(NAME, refused)
    names = ", ".join(language.name for language, _ in ships)
    workflow_command.say(f"{NAME}: ok ({names} adopted)")
    return 0
