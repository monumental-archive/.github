"""Table tests for `lint:types`' command, `belt types-lint` (#445, #2191).

Each row plants a tracked tree whose project is the canon's
scaffold/tsconfig.json, steps into it and calls `main` in this process
with the belt's own tsc and the delivered `mise/tsc-flags.txt`, then
asserts the status and every line said: each refusal before tsc runs
(no project, tsc missing, `@ts-nocheck`, a bare `@ts-expect-error`,
dependencies not installed), tsc's own red, a listing that fails, the
escaped file and the pass. Every check that can run, runs (#2500): tsc
runs past a suppression, and every project is checked and listed. The
skip, the refusals said in one run, the readers and the usage are
tests/unit/test_types_lint.py's.

Three rows hold the cull of #2191: a tsconfig tsc cannot parse, and a
project declaring `references` beside a program of its own, are tsc's
own reds under `-p` and the org's flags; a solution config checks
nothing while its projects are checked. The command asks nothing of
the config before the run.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import types_lint
from tests.repo import support as repo_support
from tests.support import shared as support
from tests.support.types_lint import (
    BARE_REMEDY,
    MODULE,
    NOCHECK_REMEDY,
    SOURCE,
    TASK,
    Planter,
    command,
)

if TYPE_CHECKING:
    from collections.abc import Callable

FLAGS = repo_support.MISE / "tsc-flags.txt"


@pytest.fixture(scope="module")
def scaffold() -> str:
    """Read the scaffold's tsconfig.json, the config every repository copies.

    Returns:
        Its text.

    """
    return (repo_support.CANON / "scaffold" / "tsconfig.json").read_text()


@pytest.fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    track: support.Track,
) -> Planter:
    """Give each row its own Planter.

    Returns:
        The row's Planter.

    """
    return Planter(tmp_path, monkeypatch, as_task, track)


@pytest.fixture(scope="module")
def clean(scaffold: str) -> dict[str, str]:
    """Lay out a project with its dependencies installed, and one clean source.

    Returns:
        The files: a row plants a copy, its own files over them.

    """
    return {"tsconfig.json": scaffold, "package.json": MODULE, "src/a.ts": SOURCE}


# A stand-in tsc that checks clean and cannot list a program's files.
NO_LISTING = """\
import sys
if "--listFiles" in sys.argv:
    print("the listing failed")
    sys.exit(3)
"""

LISTING_FAILED = 3


def test_typescript_with_no_project_is_refused(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    scaffold: str,
) -> None:
    """A project is how the org checks."""
    planted({"src/a.ts": SOURCE, "vendor/tsconfig.json": scaffold})
    status = command()
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == (
        f"{TASK}: TypeScript is tracked but no tsconfig.json is — copy"
        " scaffold/tsconfig.json\n"
        "  tsc refuses a file list when a project exists, so a project is how the"
        " org checks\n"
    )


def test_tsc_missing_is_a_finding(
    planted: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    clean: dict[str, str],
) -> None:
    """Named before any source is read."""
    tree = planted(clean)
    monkeypatch.setenv("PATH", support.git_only(tree.with_name(f"{tree.name}-bin")))
    status = command()
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        f"{TASK}: tsc missing from the belt\n",
    )


def test_ts_nocheck_is_refused_by_file_and_line(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    clean: dict[str, str],
) -> None:
    """Beside a bare directive.

    A tracked file gone from the tree has no line to show, and no project
    lists it.
    """
    tree = planted(
        clean
        | {
            "src/b.ts": "// first\n// @ts-nocheck\n// @ts-expect-error\n",
            "src/gone.ts": "// @ts-nocheck\n",
        }
    )
    (tree / "src" / "gone.ts").unlink()
    status = command()
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        f"{TASK}: @ts-nocheck disables checking for an entire file",
        "  src/b.ts:2:// @ts-nocheck",
        NOCHECK_REMEDY,
        f"{TASK}: @ts-expect-error without a written reason",
        "  src/b.ts:3:// @ts-expect-error",
        BARE_REMEDY,
        f"{TASK}: tracked TypeScript that no project checks",
        "  src/gone.ts",
        "  add it to a project's include, or give it a project — an excluded file is",
        "  unchecked, and the gate cannot tell that apart from checked-and-clean",
    ]


def test_a_bare_ts_expect_error_is_refused_by_file_and_line(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    clean: dict[str, str],
) -> None:
    """Trailing whitespace, a CR included, is still no reason; a reason is.

    tsc runs past the finding, and says each directive covers nothing.
    """
    planted(
        clean
        | {
            "src/b.ts": (
                "// @ts-expect-error   \n"
                "// @ts-expect-error the reason\n"
                "// @ts-expect-error\r\n"
            )
        }
    )
    status = command()
    out, err = capfd.readouterr()
    assert status == 1
    assert err.splitlines() == [
        f"{TASK}: @ts-expect-error without a written reason",
        "  src/b.ts:1:// @ts-expect-error   ",
        "  src/b.ts:3:// @ts-expect-error\\r",
        BARE_REMEDY,
    ]
    assert out.splitlines() == [
        f"src/b.ts({line},1): error TS2578: Unused '@ts-expect-error' directive."
        for line in (1, 2, 3)
    ]


def test_dependencies_not_installed_are_refused(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    clean: dict[str, str],
) -> None:
    """A manifest and no node_modules: nothing would be resolved."""
    tree = planted(clean)
    (tree / "node_modules").rmdir()
    status = command()
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        f"{TASK}: dependencies are not installed, so their types cannot be read",
        (
            "  install from the tracked lockfile before checking (a check against"
            " absent types"
        ),
        "  is not a weaker check, it is a green one that resolved nothing)",
    ]


def test_no_manifest_needs_no_node_modules(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    scaffold: str,
) -> None:
    """A repository with no dependencies is checked as it is."""
    # An ES module by its extension: no package.json says `"type"`.
    tree = planted({"tsconfig.json": scaffold, "src/a.mts": SOURCE})
    (tree / "node_modules").rmdir()
    status = command()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == f"{TASK}: 1 project(s) checked, 1 files covered\n"


def test_a_suppression_in_a_checked_file_alone_is_red(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    clean: dict[str, str],
) -> None:
    """Every file checked and covered: the `@ts-nocheck` alone reds the run."""
    planted(clean | {"src/b.ts": "// @ts-nocheck\nexport const b = 2;\n"})
    status = command()
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        f"{TASK}: @ts-nocheck disables checking for an entire file",
        "  src/b.ts:1:// @ts-nocheck",
        NOCHECK_REMEDY,
    ]


def test_a_clean_check_is_status_0(
    planted: Callable[[dict[str, str]], Path],
    clean: dict[str, str],
) -> None:
    """No project red: the status is 0, and the program's files are listed."""
    planted(clean)
    flags = types_lint.flag_words(FLAGS.read_text())
    status, seen = types_lint.check(["tsconfig.json"], flags)
    assert (status, "src/a.ts" in seen) == (0, True)


def test_every_project_clean_and_every_file_covered_passes(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    clean: dict[str, str],
    scaffold: str,
) -> None:
    """Two projects, three files, one of them shared."""
    planted(
        clean
        | {
            "src/b.mts": "export const b = 2;\n",
            "apps/x/tsconfig.json": scaffold,
            "apps/x/src/c.ts": "export const c = 3;\n",
        }
    )
    status = command()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == f"{TASK}: 2 project(s) checked, 3 files covered\n"


def test_tsc_s_own_red_is_the_status(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    clean: dict[str, str],
) -> None:
    """Tsc prints why; nothing is added and nothing else is checked."""
    planted(clean | {"src/b.ts": 'export const b: number = "two";\n'})
    status = command()
    out, err = capfd.readouterr()
    assert status != 0
    assert "src/b.ts(1,14): error TS2322:" in out
    assert "covered" not in out
    assert not err


def test_every_project_tsc_reds_is_said(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    clean: dict[str, str],
    scaffold: str,
) -> None:
    """A red project does not end the run: the next is checked too."""
    planted(
        clean
        | {
            "src/b.ts": 'export const b: number = "two";\n',
            "apps/x/tsconfig.json": scaffold,
            "apps/x/src/c.ts": "export const c: string = 3;\n",
        }
    )
    status = command()
    out, err = capfd.readouterr()
    assert status != 0
    assert "src/b.ts(1,14): error TS2322:" in out
    assert "src/c.ts(1,14): error TS2322:" in out
    assert "covered" not in out
    assert not err


def test_a_config_tsc_cannot_parse_is_tsc_s_red(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    clean: dict[str, str],
    scaffold: str,
) -> None:
    """Under `-p` the compiler refuses it by its own code (#2191's cull)."""
    unknown = scaffold.replace(
        '"compilerOptions": {', '"compilerOptions": {\n    "nonsense": true,', 1
    )
    planted(clean | {"tsconfig.json": unknown})
    status = command()
    out, _err = capfd.readouterr()
    assert status != 0
    assert "error TS5023: Unknown compiler option 'nonsense'" in out


def referencing(scaffold: str) -> str:
    """Make the scaffold a project referencing another, which `tsc -b` would follow.

    Returns:
        The config's text.

    """
    return scaffold.replace(
        '"compilerOptions": {',
        '"references": [{"path": "../lib"}],\n  "compilerOptions": {',
        1,
    )


def composite(scaffold: str) -> str:
    """Make the scaffold a composite project, which a reference may name.

    Returns:
        The config's text.

    """
    return scaffold.replace(
        '"compilerOptions": {', '"compilerOptions": {\n    "composite": true,', 1
    )


@pytest.mark.parametrize(
    ("lib", "codes"),
    [
        pytest.param(composite, ["TS6310"], id="a composite reference"),
        pytest.param(
            lambda scaffold: scaffold, ["TS6306", "TS6310"], id="a plain reference"
        ),
    ],
)
def test_a_project_declaring_references_is_tsc_s_red(
    lib: Callable[[str], str],
    codes: list[str],
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    scaffold: str,
) -> None:
    """The org's `--noEmit` is one a referenced project may not have (#2191's cull).

    Followed or not: the referencing project imports nothing from it.
    """
    planted({
        "package.json": MODULE,
        "app/tsconfig.json": referencing(scaffold),
        "app/src/a.ts": SOURCE,
        "lib/tsconfig.json": lib(scaffold),
        "lib/src/b.ts": "export const b: number = 1;\n",
    })
    status = command()
    out, err = capfd.readouterr()
    assert (status, err) == (1, "")
    found = [
        m.group(1)
        for m in re.finditer(r"app/tsconfig\.json\(2,18\): error (TS[0-9]+):", out)
    ]
    assert found == codes, out


def test_a_solution_config_checks_nothing_and_its_projects_are_checked(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    scaffold: str,
) -> None:
    """`files: []` + `references`: inert, every file in a project's program."""
    planted({
        "package.json": MODULE,
        "tsconfig.json": '{"files": [], "references": [{"path": "./lib"}]}\n',
        "lib/tsconfig.json": composite(scaffold),
        "lib/src/b.ts": "export const b: number = 1;\n",
    })
    status = command()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == f"{TASK}: 2 project(s) checked, 1 files covered\n"


def test_tracked_typescript_no_project_checks_is_named(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    clean: dict[str, str],
) -> None:
    """Outside every project's include, sorted."""
    planted(clean | {"tools/z.ts": SOURCE, "other/y.cts": SOURCE})
    status = command()
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        f"{TASK}: tracked TypeScript that no project checks",
        "  other/y.cts",
        "  tools/z.ts",
        "  add it to a project's include, or give it a project — an excluded file is",
        "  unchecked, and the gate cannot tell that apart from checked-and-clean",
    ]


def test_a_listing_that_fails_is_the_status(
    planted: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    clean: dict[str, str],
    scaffold: str,
) -> None:
    """What each project's listing printed is shown, and the status returned."""
    tree = planted(clean | {"apps/x/tsconfig.json": scaffold, "apps/x/c.ts": SOURCE})
    stubs = tree / "stubs"
    stubs.mkdir()
    (stubs / "tsc").write_text(f"#!{sys.executable}\n{NO_LISTING}")
    (stubs / "tsc").chmod(0o755)
    monkeypatch.setenv("PATH", support.git_only(stubs))
    status = command()
    out, err = capfd.readouterr()
    assert (status, out, err) == (LISTING_FAILED, "the listing failed\n" * 2, "")


def test_tsc_writes_no_build_state_into_the_tree(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    clean: dict[str, str],
    scaffold: str,
) -> None:
    """An incremental project: its build info goes to scratch, never the tree."""
    project = '{"extends": "./base.json", "compilerOptions": {"incremental": true}}\n'
    tree = planted(clean | {"base.json": scaffold, "tsconfig.json": project})
    before = sorted(tree.rglob("*"))
    status = command()
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        0,
        f"{TASK}: 1 project(s) checked, 1 files covered\n",
        "",
    )
    assert sorted(tree.rglob("*")) == before


def test_a_tree_entered_by_a_link_is_listed_from_it(
    planted: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    clean: dict[str, str],
) -> None:
    """$PWD naming a link to the tree: tsc's listing is still the tree's.

    tsc is Go, which answers its working directory from $PWD where that
    names it, so the command states the directory Python resolved.
    """
    planted(clean)
    # The planted tree is the working directory, entered here by a link.
    link = Path.cwd().parent / "link"
    link.symlink_to(Path.cwd())
    monkeypatch.chdir(link)
    monkeypatch.setenv("PWD", str(link))
    status = command()
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        0,
        f"{TASK}: 1 project(s) checked, 1 files covered\n",
        "",
    )
