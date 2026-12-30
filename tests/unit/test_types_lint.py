"""Table tests for `lint:types`' command, `belt types-lint` (#445, #2191).

Each row plants a tracked tree, steps into it and calls `main` in this
process, then asserts the status and every line said. Most run the
belt's own tsc under the delivered `mise/tsc-flags.txt`: each refusal
(no project, tsc missing, `@ts-nocheck`, a bare `@ts-expect-error`,
dependencies not installed, which a tool `mise lock` locked does not ask
for, #3280), tsc's own red, the escaped file and the
pass. Every check that can run, runs (#2500): tsc runs past a
suppression, and every project is checked and listed. Where the row is
about what tsc is asked, or the status of a red the real one does not
give, a stand-in tsc answers. The rest hold the readers (the flags'
words, tsc's listing, a marked file's lines) and the usage.

Three rows hold the cull of #2191: a tsconfig tsc cannot parse, and a
project declaring `references` beside a program of its own, are tsc's
own reds under `-p` and the org's flags; a solution config checks
nothing while its projects are checked. The command asks nothing of
the config before the run.

The config every repository copies, scaffold/tsconfig.json, is checked
by the task itself in tests/repo/test_import_extensions.py.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import types_lint
from tests.support import mise_npm
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import standins

TASK = "lint:types"
SOURCE = "export const a = 1;\n"
MODULE = '{"name": "fixture", "private": true, "type": "module"}\n'
PROJECT = '{"compilerOptions": {"module": "nodenext"}, "include": ["src"]}\n'
# A project, its dependencies installed, and one clean source.
CLEAN = {"tsconfig.json": PROJECT, "package.json": MODULE, "src/a.ts": SOURCE}

NOCHECK_REMEDY = (
    "  use @ts-expect-error with a written reason on the single line that needs it"
)
BARE_REMEDY = (
    "  the compiler retires the directive when the error goes; it cannot supply the why"
)

# A stand-in tsc: it keeps its command line beside itself, says what it
# was asked (`check <config>` or `list <config>`), and ends with the status
# STUB_REDS gives that ask (`<ask>=<status>;` for each red one), or 0.
STAND_IN = """\
#!/bin/sh
printf '%s\\n' "$*" >> "$0.runs"
case "$*" in *--listFilesOnly) asked="list $2" ;; *) asked="check $2" ;; esac
echo "$asked"
red="${STUB_REDS#*"$asked="}"
[ "$red" = "$STUB_REDS" ] || exit "${red%%;*}"
"""


@pytest.fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    track: support.Track,
) -> Callable[[dict[str, str]], Path]:
    """Plant a row's files as a tracked tree and stand in it, as the task does.

    Returns:
        The planter: it makes node_modules too, and returns the tree.

    """

    def plant(files: dict[str, str]) -> Path:
        as_task(TASK)
        for name, text in files.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text)
        track(tmp_path)
        (tmp_path / "node_modules").mkdir()
        monkeypatch.chdir(tmp_path)
        return tmp_path

    return plant


@pytest.fixture
def stand_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Callable[[dict[str, int]], Path]:
    """Put a stand-in tsc on PATH, with git and nothing else.

    Returns:
        The installer: given the status of each ask that is red, it
        returns the file the stand-in keeps its command lines in.

    """

    def install(reds: dict[str, int]) -> Path:
        directory = tmp_path.with_name(f"{tmp_path.name}-bin")
        monkeypatch.setenv("PATH", support.git_only(directory))
        told = "".join(f"{ask}={code};" for ask, code in reds.items())
        monkeypatch.setenv("STUB_REDS", told)
        store.plant(directory / "tsc", STAND_IN)
        return directory / "tsc.runs"

    return install


def command() -> int:
    """Run the command as the task file does.

    Returns:
        Its status.

    """
    return types_lint.main([])


@pytest.mark.parametrize(
    "files",
    [
        pytest.param({"README": "x\n"}, id="nothing tracked"),
        pytest.param({"vendor/v.ts": SOURCE}, id="vendored only"),
    ],
)
def test_no_typescript_tracked_is_a_skip(
    files: dict[str, str],
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
    flushed: Callable[[], support.Flushed],
) -> None:
    """An untracked source is not one either."""
    tree = planted(files)
    (tree / "loose.ts").write_text(SOURCE)
    said = flushed()
    status = command()
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")
    assert said.at == [said.getvalue()] == [f"{TASK}: no TypeScript tracked, skipped\n"]


def test_every_refusal_before_tsc_is_said_in_one_run(
    planted: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No project, no tsc, both suppressions and no node_modules: five reds, one."""
    tree = planted({
        "package.json": MODULE,
        "src/b.ts": "// @ts-nocheck\n// @ts-expect-error\n",
    })
    (tree / "node_modules").rmdir()
    monkeypatch.setenv("PATH", support.git_only(tree.with_name(f"{tree.name}-bin")))
    status = command()
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        (
            f"{TASK}: TypeScript is tracked but no tsconfig.json is — copy"
            " scaffold/tsconfig.json"
        ),
        (
            "  tsc refuses a file list when a project exists, so a project is how"
            " the org checks"
        ),
        f"{TASK}: tsc missing from the belt",
        f"  {support.lacks('typescript')}",
        f"{TASK}: @ts-nocheck disables checking for an entire file",
        "  src/b.ts:1:// @ts-nocheck",
        NOCHECK_REMEDY,
        f"{TASK}: @ts-expect-error without a written reason",
        "  src/b.ts:2:// @ts-expect-error",
        BARE_REMEDY,
        f"{TASK}: dependencies are not installed, so their types cannot be read",
        (
            "  install from the tracked lockfile before checking (a check against"
            " absent types"
        ),
        "  is not a weaker check, it is a green one that resolved nothing)",
    ]


def test_typescript_with_no_project_is_refused(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A project is how the org checks."""
    planted({"src/a.ts": SOURCE, "vendor/tsconfig.json": PROJECT})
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
) -> None:
    """Named before any source is read."""
    tree = planted(CLEAN)
    monkeypatch.setenv("PATH", support.git_only(tree.with_name(f"{tree.name}-bin")))
    status = command()
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        f"{TASK}: tsc missing from the belt\n  {support.lacks('typescript')}\n",
    )


def test_ts_nocheck_is_refused_by_file_and_line(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Beside a bare directive.

    A tracked file gone from the tree has no line to show, and no project
    lists it.
    """
    tree = planted(
        CLEAN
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
) -> None:
    """Trailing whitespace, a CR included, is still no reason; a reason is.

    tsc runs past the finding, and says each directive covers nothing.
    """
    planted(
        CLEAN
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
    assert status == 2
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


def suppressing(directive: str) -> str:
    """Write a source whose one error `directive` covers.

    Returns:
        Its text, the directive on line 2.

    """
    return (
        "export const f = (g: (n: number) => void): void => {\n"
        f"  {directive}\n"
        '  g("x");\n'
        "};\n"
    )


def test_a_reason_is_written_before_the_comment_ends(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Tsc honours a block comment's directive, so its end is no reason."""
    planted(
        CLEAN
        | {
            "src/b.ts": suppressing("/* @ts-expect-error */"),
            "src/c.ts": suppressing("/* @ts-expect-error: g is wrong */"),
        }
    )
    status = command()
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        f"{TASK}: @ts-expect-error without a written reason",
        "  src/b.ts:2:  /* @ts-expect-error */",
        BARE_REMEDY,
    ]


def test_dependencies_not_installed_are_refused(
    planted: Callable[[dict[str, str]], Path],
    stand_in: Callable[[dict[str, int]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A manifest and no node_modules: nothing would be resolved, so no tsc."""
    tree = planted(CLEAN)
    asked = stand_in({})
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
    assert not asked.exists()


def test_no_manifest_needs_no_node_modules(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A repository with no dependencies is checked as it is."""
    # An ES module by its extension: no package.json says `"type"`.
    tree = planted({"tsconfig.json": PROJECT, "src/a.mts": SOURCE})
    (tree / "node_modules").rmdir()
    status = command()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == f"{TASK}: 1 project(s) checked, 1 files covered\n"


def test_a_tool_mise_locked_needs_no_node_modules(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The package.json `mise lock` wrote is a tool's: mise installs it (#3280)."""
    package = (mise_npm.RECORDED / mise_npm.FILES[mise_npm.PACKAGE]).read_text()
    tree = planted({
        "tsconfig.json": PROJECT,
        "src/a.mts": SOURCE,
        mise_npm.PACKAGE: package,
    })
    (tree / "node_modules").rmdir()
    status = command()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == f"{TASK}: 1 project(s) checked, 1 files covered\n"


def test_a_suppression_in_a_checked_file_alone_is_red(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every file checked and covered: the `@ts-nocheck` alone reds the run."""
    planted(CLEAN | {"src/b.ts": "// @ts-nocheck\nexport const b = 2;\n"})
    status = command()
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        f"{TASK}: @ts-nocheck disables checking for an entire file",
        "  src/b.ts:1:// @ts-nocheck",
        NOCHECK_REMEDY,
    ]


def test_every_project_clean_and_every_file_covered_passes(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Two projects, three files."""
    planted(
        CLEAN
        | {
            "src/b.mts": "export const b = 2;\n",
            "apps/x/tsconfig.json": PROJECT,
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
) -> None:
    """Tsc prints why, and nothing is added."""
    planted(CLEAN | {"src/b.ts": 'export const b: number = "two";\n'})
    status = command()
    out, err = capfd.readouterr()
    assert (status, err) == (2, "")
    assert out == (
        "src/b.ts(1,14): error TS2322: Type 'string' is not assignable to type"
        " 'number'.\n"
    )


def test_every_project_tsc_reds_is_said(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A red project does not end the run: the next is checked too."""
    planted(
        CLEAN
        | {
            "src/b.ts": 'export const b: number = "two";\n',
            "apps/x/tsconfig.json": PROJECT,
            "apps/x/src/c.ts": "export const c: string = 3;\n",
        }
    )
    status = command()
    out, err = capfd.readouterr()
    assert (status, err) == (2, "")
    assert out == (
        "apps/x/src/c.ts(1,14): error TS2322: Type 'number' is not assignable to"
        " type 'string'.\n"
        "src/b.ts(1,14): error TS2322: Type 'string' is not assignable to type"
        " 'number'.\n"
    )


def test_a_flag_beats_the_projects_own_config(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The delivered flags hold a project that turns the level down."""
    lax = (
        '{"compilerOptions": {"module": "nodenext", "strict": false},'
        ' "include": ["src"]}\n'
    )
    planted(CLEAN | {"tsconfig.json": lax, "src/b.ts": "export const b: 1 = null;\n"})
    status = command()
    out, err = capfd.readouterr()
    assert (status, err) == (2, "")
    assert out == (
        "src/b.ts(1,14): error TS2322: Type 'null' is not assignable to type '1'.\n"
    )


def test_a_config_tsc_cannot_parse_is_tsc_s_red(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Under `-p` the compiler refuses it by its own code (#2191's cull)."""
    unknown = '{"compilerOptions": {"module": "nodenext", "nonsense": true}}\n'
    planted(CLEAN | {"tsconfig.json": unknown})
    status = command()
    out, err = capfd.readouterr()
    assert (status, err) == (2, "")
    assert out == (
        "tsconfig.json(1,44): error TS5023: Unknown compiler option 'nonsense'.\n"
    )


# A project stating the org's `noEmit` dial, as every config must, and
# the same one made a project another may reference.
NO_EMIT = (
    '{"compilerOptions": {"module": "nodenext", "noEmit": true}, "include": ["src"]}\n'
)
COMPOSITE = NO_EMIT.replace('"noEmit": true', '"noEmit": true, "composite": true')


@pytest.mark.parametrize(
    ("lib", "codes"),
    [
        pytest.param(COMPOSITE, ["TS6310"], id="a composite reference"),
        pytest.param(NO_EMIT, ["TS6306", "TS6310"], id="a plain reference"),
    ],
)
def test_a_project_declaring_references_is_tsc_s_red(
    lib: str,
    codes: list[str],
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A referenced config may not state the org's `noEmit` (#2191's cull).

    Followed or not: the referencing project imports nothing from it.
    """
    planted({
        "package.json": MODULE,
        "app/tsconfig.json": (
            '{"references": [{"path": "../lib"}],'
            ' "compilerOptions": {"module": "nodenext"}, "include": ["src"]}\n'
        ),
        "app/src/a.ts": SOURCE,
        "lib/tsconfig.json": lib,
        "lib/src/b.ts": "export const b: number = 1;\n",
    })
    status = command()
    out, err = capfd.readouterr()
    assert (status, err) == (2, "")
    assert re.findall(
        r"^app/tsconfig\.json\(1,17\): error (TS[0-9]+):", out, re.MULTILINE
    ) == (codes), out


def test_a_solution_config_checks_nothing_and_its_projects_are_checked(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`files: []` + `references`: inert, every file in a project's program."""
    planted({
        "package.json": MODULE,
        "tsconfig.json": '{"files": [], "references": [{"path": "./lib"}]}\n',
        "lib/tsconfig.json": COMPOSITE,
        "lib/src/b.ts": "export const b: number = 1;\n",
    })
    status = command()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == f"{TASK}: 2 project(s) checked, 1 files covered\n"


def test_tracked_typescript_no_project_checks_is_named(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Outside every project's include, sorted."""
    planted(CLEAN | {"tools/z.ts": SOURCE, "other/y.cts": SOURCE})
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


def test_what_tsc_is_asked(
    planted: Callable[[dict[str, str]], Path],
    stand_in: Callable[[dict[str, int]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A project is checked under the flags given, then listed."""
    tree = planted(CLEAN)
    runs = stand_in({})
    checked = types_lint.check(["tsconfig.json"], ["--strict", "--noEmit"])
    assert checked == (0, {"list tsconfig.json"})
    assert capfd.readouterr() == ("check tsconfig.json\n", "")
    check, listing = runs.read_text().splitlines()
    *project, info, strict, no_emit = check.split(" ")
    assert (project, strict, no_emit) == (
        ["-p", "tsconfig.json", "--tsBuildInfoFile"],
        "--strict",
        "--noEmit",
    )
    assert Path(info).is_absolute()
    assert tree not in Path(info).parents
    assert listing == "-p tsconfig.json --noEmit --listFilesOnly"


@pytest.mark.parametrize(
    ("reds", "said"),
    [
        pytest.param(
            {"check a/tsconfig.json": 2, "check b/tsconfig.json": 3},
            ["check a/tsconfig.json", "check b/tsconfig.json"],
            id="two checks",
        ),
        pytest.param(
            {"list a/tsconfig.json": 3, "list b/tsconfig.json": 4},
            [
                "check a/tsconfig.json",
                "list a/tsconfig.json",
                "check b/tsconfig.json",
                "list b/tsconfig.json",
            ],
            id="two listings",
        ),
        pytest.param(
            {"list a/tsconfig.json": 3, "check b/tsconfig.json": 2},
            ["check a/tsconfig.json", "list a/tsconfig.json", "check b/tsconfig.json"],
            id="a listing, then a check",
        ),
        pytest.param(
            {"check b/tsconfig.json": 2},
            ["check a/tsconfig.json", "check b/tsconfig.json"],
            id="the second project alone",
        ),
    ],
)
def test_the_first_red_is_the_status(
    reds: dict[str, int],
    said: list[str],
    planted: Callable[[dict[str, str]], Path],
    stand_in: Callable[[dict[str, int]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every project is still asked, and a listing that fails is shown.

    `reds` is in the order the asks are made, so its first is the status.
    Files no project listed are not judged: a listing is missing.
    """
    planted({
        "a/tsconfig.json": PROJECT,
        "b/tsconfig.json": PROJECT,
        "src/a.ts": SOURCE,
    })
    stand_in(reds)
    status = command()
    out, err = capfd.readouterr()
    assert (status, out.splitlines(), err) == (
        next(iter(reds.values())),
        said,
        "",
    )


def test_a_failed_listing_is_out_before_the_next_project_is_checked(
    planted: Callable[[dict[str, str]], Path],
    stand_in: Callable[[dict[str, int]], Path],
    flushed: Callable[[], support.Flushed],
) -> None:
    """Tsc writes to the same output, so what was read from it goes first."""
    planted(CLEAN)
    stand_in({"list tsconfig.json": 3})
    said = flushed()
    assert command() == 3
    assert said.at == [said.getvalue()] == ["list tsconfig.json\n"]


def test_tsc_writes_no_build_state_into_the_tree(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An incremental project: its build info goes to scratch, never the tree."""
    project = '{"extends": "./base.json", "compilerOptions": {"incremental": true}}\n'
    tree = planted(CLEAN | {"base.json": PROJECT, "tsconfig.json": project})
    before = sorted(tree.rglob("*"))
    status = command()
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        0,
        f"{TASK}: 1 project(s) checked, 1 files covered\n",
        "",
    )
    assert sorted(tree.rglob("*")) == before


def test_an_option_legal_only_without_emit_is_listed(
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The listing is run as the check is, with nothing to emit."""
    project = (
        '{"compilerOptions": {"module": "nodenext",'
        ' "allowImportingTsExtensions": true}, "include": ["src"]}\n'
    )
    planted(CLEAN | {"tsconfig.json": project})
    status = command()
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        0,
        f"{TASK}: 1 project(s) checked, 1 files covered\n",
        "",
    )


def test_a_tree_entered_by_a_link_is_listed_from_it(
    planted: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """$PWD naming a link to the tree: tsc's listing is still the tree's.

    tsc is Go, which answers its working directory from $PWD where that
    names it, so the command states the directory Python resolved.
    """
    tree = planted(CLEAN)
    link = tree.with_name(f"{tree.name}-link")
    link.symlink_to(tree)
    monkeypatch.chdir(link)
    monkeypatch.setenv("PWD", str(link))
    status = command()
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        0,
        f"{TASK}: 1 project(s) checked, 1 files covered\n",
        "",
    )


def test_the_flags_are_every_word_outside_the_comments() -> None:
    """Comments and blank lines are not flags; a value is its own word."""
    text = "--a\n\n# --no\n--b false  # why\n  --c\n"
    assert types_lint.flag_words(text) == ["--a", "--b", "false", "--c"]


def test_a_listing_is_read_relative_to_the_tree() -> None:
    """Under the tree, relative; anywhere else, as printed."""
    text = b"/t/src/a.ts\n/lib/lib.es5.d.ts\n/tx/b.ts\n"
    assert types_lint.listed(text, "/t") == {
        "src/a.ts",
        "/lib/lib.es5.d.ts",
        "/tx/b.ts",
    }


def test_a_line_that_is_not_utf8_is_shown_replaced(tmp_path: Path) -> None:
    """The finding is text whatever the file's bytes."""
    path = tmp_path / "a.ts"
    path.write_bytes(b"\xff // @ts-nocheck\n")
    found = types_lint.marked([str(path)], re.compile(rb"@ts-nocheck"))
    assert found == [f"{path}:1:� // @ts-nocheck"]


def test_a_file_that_cannot_be_read_does_not_end_the_reading(tmp_path: Path) -> None:
    """Tracked and deleted, then a marked file: the marked file still named."""
    path = tmp_path / "b.ts"
    path.write_text("// @ts-nocheck\n")
    paths = [str(tmp_path / "gone.ts"), str(path)]
    found = types_lint.marked(paths, types_lint.NOCHECK)
    assert found == [f"{path}:1:// @ts-nocheck"]


def test_a_flags_file_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """--flags: argparse's exit 2, usage and error; the file is the belt's (#2681)."""
    with pytest.raises(SystemExit) as ended:
        types_lint.main(["--flags", "x"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt types-lint [-h]",
        "belt types-lint: error: unrecognized arguments: --flags x",
    ]


def test_a_listed_name_that_is_not_utf8_is_the_name_git_lists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """It was a traceback (#3658)."""
    store.plant(tmp_path / "bin" / "tsc", "#!/bin/sh\nprintf 'a\\377.ts\\n'\n")
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    assert types_lint.check(["tsconfig.json"], []) == (0, {"a\udcff.ts"})
