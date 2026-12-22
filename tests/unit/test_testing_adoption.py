"""Table tests for `lint:test-adoption` (#1910).

A repository could ship a language with no mutation file and no
`.coverage-floor`, and every leg skipped clean, by name, green. Each
row tracks the named files in a tree of its own and runs the judgment
there, in this process, ended as the launcher ends it: the command
reads the tracked files itself (#2706), and asks each mutation leg's
own first step whether the tree adopts it (#2895).

Each red row asserts its message, not just the exit status: a planted
row scored on exit alone can pass for the wrong reason. The task's
file over the canon's own tree is tests/repo/test_testing_adoption.py's.
"""

from typing import TYPE_CHECKING, NamedTuple, Protocol

import pytest

from belt import launcher, testing_adoption
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:test-adoption"
FLOOR = ".coverage-floor"
MUTATION = "tracking it adopts the leg; docs/tooling-verdicts.md says what it holds"
ADOPT = "mise run coverage:adopt writes it"
NO_MUTMUT = "no mutmut configuration tracked (setup.cfg [mutmut])"
SKIPPED = f"{TASK}: ships none of Rust, Go, Python, TypeScript, skipped\n"


class Judged(NamedTuple):
    """What one in-process judgment answered."""

    returncode: int
    stdout: str
    stderr: str


class Lint(Protocol):
    """Judge a tracked tree of the named files, in this process."""

    def __call__(self, files: list[str], setup: str = support.MUTMUT_SETUP) -> Judged:
        """Judge the files, with a README beside them, all tracked.

        Each is empty but `setup.cfg`, which holds `setup`.
        """
        ...


@pytest.fixture
def lint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
    track: support.Track,
) -> Lint:
    """Give a row the judgment over a tree tracking the named files.

    Returns:
        The judge: the files written and tracked, then `main`, ended.

    """
    as_task(TASK)
    monkeypatch.chdir(tmp_path)

    def judged(files: list[str], setup: str = support.MUTMUT_SETUP) -> Judged:
        for name in ["README.md", *files]:
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(setup if name == "setup.cfg" else "")
        track(tmp_path)
        status = launcher.ended(lambda: testing_adoption.main([]))
        out, err = capfd.readouterr()
        return Judged(status, out, err)

    return judged


# A shipped language tracks its mutation file and a floor.
def test_rust_without_its_mutation_file_is_red(lint: Lint) -> None:
    """`Cargo.toml` with no `.cargo/mutants.toml`: red, naming all three."""
    done = lint(["Cargo.toml", "src/lib.rs", FLOOR])
    assert done.returncode == 1, done.stdout
    assert not done.stdout
    assert (
        f"{TASK}: ships Rust (Cargo.toml) but no"
        f" .cargo/mutants.toml tracked — {MUTATION}\n"
    ) == done.stderr


def test_go_without_a_gomuignore_is_red(lint: Lint) -> None:
    """`go.mod` with no `.gomuignore`: red, in the Go leg's words."""
    done = lint(["go.mod", FLOOR])
    assert done.returncode == 1, done.stdout
    assert (
        f"{TASK}: ships Go (go.mod) but no .gomuignore tracked — {MUTATION}\n"
    ) == done.stderr


def test_go_without_a_floor_is_red(lint: Lint) -> None:
    """`go.mod` and `.gomuignore` with no floor: red, naming `coverage:adopt`."""
    done = lint(["go.mod", ".gomuignore", "main.go"])
    assert done.returncode == 1, done.stdout
    assert f"{TASK}: ships Go (go.mod) but tracks no {FLOOR} — {ADOPT}\n" == done.stderr


def test_each_missing_file_is_its_own_line(lint: Lint) -> None:
    """Two languages, nothing adopted: a line per mutation file, one floor line."""
    done = lint(["crates/b/Cargo.toml", "Cargo.toml", "tools/x.py"])
    assert done.returncode == 1, done.stdout
    assert (
        f"{TASK}: ships Rust (Cargo.toml) but no"
        f" .cargo/mutants.toml tracked — {MUTATION}\n"
        f"{TASK}: ships Python (tools/x.py) but {NO_MUTMUT} — {MUTATION}\n"
        f"{TASK}: ships Rust (Cargo.toml), Python (tools/x.py)"
        f" but tracks no {FLOOR} — {ADOPT}\n"
    ) == done.stderr


def test_python_tests_alone_ship_no_python(lint: Lint) -> None:
    """A tree whose only `.py` is a test, property or conftest is green."""
    done = lint(["tests/test_x.py", "tests/prop_x.py", "tests/conftest.py"])
    assert done.returncode == 0, done.stderr
    assert done.stdout == SKIPPED


def test_python_without_a_setup_cfg_is_red(lint: Lint) -> None:
    """One non-test `.py` is shipped Python: red without `setup.cfg`."""
    done = lint(["tools/x.py", FLOOR])
    assert done.returncode == 1, done.stdout
    assert (
        f"{TASK}: ships Python (tools/x.py) but {NO_MUTMUT} — {MUTATION}\n"
    ) == done.stderr


def test_a_setup_cfg_with_no_mutmut_section_is_red(lint: Lint) -> None:
    """A `setup.cfg` tracked for another tool adopts nothing (#2895)."""
    done = lint(["tools/x.py", "setup.cfg", FLOOR], setup="[flake8]\n")
    assert done == (
        1,
        "",
        f"{TASK}: ships Python (tools/x.py) but {NO_MUTMUT} — {MUTATION}\n",
    )


def test_a_leg_that_refuses_is_said_beside_the_rest(lint: Lint) -> None:
    """A refused configuration, in the leg's words, hides no other line (#2500)."""
    done = lint(
        ["Cargo.toml", "tools/x.py", "setup.cfg", "src/a.ts", "stryker.config.mjs"],
        setup="[mutmut]\n",
    )
    assert done == (
        1,
        "",
        (
            f"{TASK}: ships Rust (Cargo.toml) but no"
            f" .cargo/mutants.toml tracked — {MUTATION}\n"
            f"{TASK}: python: setup.cfg [mutmut] names no source_paths\n"
            f"{TASK}: typescript: a StrykerJS config the leg cannot read:"
            " stryker.config.mjs\n"
            "  the leg reads stryker.config.json only; move the config there\n"
            f"{TASK}: ships Rust (Cargo.toml), Python (tools/x.py), TypeScript"
            f" (src/a.ts) but tracks no {FLOOR} — {ADOPT}\n"
        ),
    )


def test_typescript_without_stryker_is_red(lint: Lint) -> None:
    """A TypeScript source with no `stryker.config.json`: red."""
    done = lint(["src/a.ts", FLOOR])
    assert done.returncode == 1, done.stdout
    assert (
        f"{TASK}: ships TypeScript (src/a.ts) but no"
        f" stryker.config.json tracked — {MUTATION}\n"
    ) == done.stderr


def test_typescript_declarations_and_tests_ship_nothing(lint: Lint) -> None:
    """Declarations, tests and specs alone are green."""
    done = lint(["src/a.d.ts", "src/a.test.ts", "src/b.spec.tsx", "src/c.d.mts"])
    assert done.returncode == 0, done.stderr
    assert done.stdout == SKIPPED


@pytest.mark.parametrize("files", [["fuzz/Cargo.toml"], ["vendor/dep/Cargo.toml"]])
def test_fuzz_and_vendored_crates_ship_nothing(files: list[str], lint: Lint) -> None:
    """A `Cargo.toml` only under `fuzz/` or `vendor/` is green."""
    done = lint(files)
    assert done.returncode == 0, done.stderr
    assert done.stdout == SKIPPED


def test_vendored_python_and_typescript_ship_nothing(lint: Lint) -> None:
    """vendor/ is someone else's code, as in every belt lint."""
    done = lint(["vendor/lib/x.py", "vendor/lib/a.ts"])
    assert done.returncode == 0, done.stderr
    assert done.stdout == SKIPPED


@pytest.mark.parametrize(
    ("name", "files"),
    [
        ("Rust", ["Cargo.toml", ".cargo/mutants.toml"]),
        ("Go", ["go.mod", ".gomuignore"]),
        ("Python", ["tools/x.py", "setup.cfg"]),
        ("TypeScript", ["src/a.ts", "stryker.config.json"]),
    ],
)
def test_an_adopted_tree_is_green_in_each_language(
    name: str, files: list[str], lint: Lint
) -> None:
    """Each language with its mutation file and a floor is green."""
    done = lint([*files, FLOOR])
    assert done.returncode == 0, done.stderr
    assert f"{TASK}: ok ({name} adopted)\n" == done.stdout


def test_the_shallowest_file_is_named_before_the_first_by_name(lint: Lint) -> None:
    """The crate nearest the root is shown, though another sorts first."""
    done = lint(["a/b/Cargo.toml", "z/Cargo.toml", FLOOR])
    assert done.returncode == 1, done.stdout
    assert (
        f"{TASK}: ships Rust (z/Cargo.toml) but no"
        f" .cargo/mutants.toml tracked — {MUTATION}\n"
    ) == done.stderr


def test_every_adopted_language_is_named(lint: Lint) -> None:
    """Two languages adopted: both named, in the table's order."""
    done = lint(["go.mod", ".gomuignore", "tools/x.py", "setup.cfg", FLOOR])
    assert done.returncode == 0, done.stderr
    assert f"{TASK}: ok (Go, Python adopted)\n" == done.stdout


def test_the_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """`--help`: the usage line and what the command judges."""
    with pytest.raises(SystemExit) as ended:
        testing_adoption.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[:3] == [
        "usage: belt testing-adoption [-h]",
        "",
        "Judge the tracked tree",
    ]


def test_a_nested_go_mod_is_not_shipped_go(lint: Lint) -> None:
    """Go ships from the root `go.mod`, as the Go leg reads it."""
    done = lint(["tools/go.mod"])
    assert done.returncode == 0, done.stderr
    assert done.stdout == SKIPPED


def test_a_file_on_disk_that_git_does_not_track_ships_nothing(
    lint: Lint, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The command reads the tracked files, never the directory's walk."""
    assert lint([]) == (0, SKIPPED, "")
    (tmp_path / "x.py").touch()
    status = launcher.ended(lambda: testing_adoption.main([]))
    assert (status, *capfd.readouterr()) == (0, SKIPPED, "")
