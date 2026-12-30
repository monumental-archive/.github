"""Table tests for `lint:biome` and `fix:biome`'s command (#2191).

Each row plants a tracked tree, steps into it and calls `belt biome`'s
`main` in this process, with the belt's own biome and tsc or a stand-in
biome first on PATH, then asserts the status, every line said, and that
the generated config is the one file the belt keeps: the skip, the nested config
refused, a file-wide suppression,
every refusal said in one run, a tsconfig tsc refuses and tsc missing
(both ending the generator), a generator finding, the clean and red
lint, the summary shape refused, a report the loader refuses named by
its reason, a biome that wrote no report named by its status (#3846),
the fix written, a finding the fix leaves at 0, the fix's status when
biome writes no summary (#2496), and the package.json `mise lock`
writes: left alone by both, and claiming no domain (#3280).

The generator's own rows are tests/unit/test_biome_config.py's; the task end
to end, through mise, is tests/repo/test_biome_suppressions.py's and
tests/repo/test_import_extensions.py's.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import biome, biome_suppressions, launcher
from belt.decoded import UndecodableError
from tests.support import mise_npm, trees
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import standins

SOURCE = "export const a: number = 1;\n"
NOT_FORMATTED = "export const a: number   =   1\n"
# A lint finding biome cannot fix: a `debugger` statement.
DEBUGGER = "export function f(): void {\n  debugger;\n}\n"
# A switch over a closed union with every case, which needs no `default:`.
EXHAUSTIVE = """\
export function opposite(side: "left" | "right"): "left" | "right" {
  switch (side) {
    case "left":
      return "right";
    case "right":
      return "left";
  }
}
"""
# A module only Node has.
NODE = 'import { sep } from "node:path";\n\nexport const a: string = sep;\n'
# A stand-in biome: writes the row's report, its bytes as the environment
# holds them, keeps how it was started, a line for each run, and exits with
# the row's status.
STUB = """\
import os, sys
with open(os.environ["STUB_RUNS"], "a") as runs:
    print(*sys.argv[1:], file=runs)
for arg in sys.argv[1:]:
    if arg.startswith("--reporter-file=") and os.environb[b"STUB_REPORT"]:
        with open(arg.split("=", 1)[1], "wb") as out:
            out.write(os.environb[b"STUB_REPORT"])
print("stub biome:", *(a.split("=")[0] for a in sys.argv[1:] if a[:2] == "--"))
sys.exit(int(os.environ["STUB_RC"]))
"""
# The stand-in's status where it refuses to run.
REFUSED = 7
SHAPE = [
    "biome's JSON summary is not the shape this task reads — the reporter is",
    (
        "  experimental and may move in a PATCH release, so a shape change fails"
        " rather than"
    ),
    "  silently counting zero. Re-read the reporter output and update the task.",
]


# What biome wrote (testdata/SOURCE.md).
RECORDED = Path(__file__).parents[1] / "testdata" / "biome-2.6.11"


def summary(**counts: object) -> str:
    """Write a report of one file read and clean, but for these counts.

    Returns:
        The document.

    """
    clean = {"errors": 0, "warnings": 0, "infos": 0, "skipped": 0, "changed": 0}
    return json.dumps({"summary": {**clean, "unchanged": 1, **counts}})


class Tree:
    """A planted tree the row stands in, and the command run in it."""

    def __init__(
        self,
        root: Path,
        monkeypatch: pytest.MonkeyPatch,
        as_task: Callable[[str], None],
        track: support.Track,
        store: standins.Store,
    ) -> None:
        """Keep what planting needs."""
        self.root = root
        self.monkeypatch = monkeypatch
        self.as_task = as_task
        self.track = track
        self.store = store

    def plant(self, files: dict[str, str]) -> None:
        """Write and track `files`, then step in."""
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        self.track(self.root)
        self.monkeypatch.chdir(self.root)

    def narrow(self) -> Path:
        """Make PATH one directory that holds git alone.

        Returns:
            The directory, for a row to plant its stubs in.

        """
        bins = self.root.parent / f"{self.root.name}-bin"
        self.monkeypatch.setenv("PATH", support.git_only(bins))
        return bins

    def stub(self, report: str, status: int) -> Path:
        """Put the stand-in biome on the narrowed PATH.

        Returns:
            The file it writes each run's arguments to, a line for each run.

        """
        self.store.plant(self.narrow() / "biome", f"#!{sys.executable}\n{STUB}")
        self.monkeypatch.setenv("STUB_REPORT", report)
        self.monkeypatch.setenv("STUB_RC", str(status))
        runs = self.root.parent / f"{self.root.name}-runs"
        self.monkeypatch.setenv("STUB_RUNS", str(runs))
        return runs

    def run(self, mode: str) -> int:
        """Run the command as the task file does, under the task's name.

        What the belt keeps in the tree after it is biome's config, or
        nothing where the run ended before there was one.

        Returns:
            Its status.

        """
        self.as_task(biome.TASKS[mode])
        status = launcher.ended(lambda: biome.main([mode]))
        left = {path.relative_to(self.root) for path in self.root.glob(".belt*/*")}
        assert left <= {Path(".belt", biome.CONFIG)}
        return status


@pytest.fixture
def tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    track: support.Track,
    store: standins.Store,
) -> Tree:
    """Give a row an empty tree to plant.

    Returns:
        The tree.

    """
    root = tmp_path / "tree"
    root.mkdir()
    return Tree(root, monkeypatch, as_task, track, store)


@pytest.mark.parametrize("mode", ["lint", "fix"])
def test_nothing_biome_parses_is_a_skip(
    mode: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Vendored and untracked files are not the repository's."""
    tree.plant({"README.md": "x\n", "vendor/v.ts": SOURCE})
    (tree.root / "loose.ts").write_text(SOURCE)
    status = tree.run(mode)
    said = f"{mode}:biome: nothing biome parses is tracked, skipped\n"
    assert (status, *capfd.readouterr()) == (0, said, "")


@pytest.mark.parametrize("mode", ["lint", "fix"])
def test_a_config_other_than_the_root_biome_json_is_refused(
    mode: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each named; the root `biome.json` is not among them."""
    tree.plant({
        "a.ts": SOURCE,
        "biome.json": "{}\n",
        "biome.jsonc": "{}\n",
        "apps/x/biome.json": "{}\n",
    })
    status = tree.run(mode)
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        (
            f"{mode}:biome: a repo declares its biome domains in a root biome.json"
            " and nowhere else"
        ),
        "  tracked: apps/x/biome.json",
        "  tracked: biome.jsonc",
        (
            "  a nested config takes root:false + extends and may then switch a rule"
            " off in one"
        ),
        (
            "  subtree — biome's own monorepo guide demonstrates exactly that; the org"
            " has no"
        ),
        (
            "  such surface. A .jsonc root is refused for the plainer reason: one"
            " shape, one name."
        ),
    ]


def test_lint_refuses_a_file_wide_suppression_before_generating(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """belt/biome_suppressions.py's finding; nothing generated."""
    tree.plant({"a.ts": f"// biome-ignore-all lint/x/y: z\n{SOURCE}"})
    status = tree.run("lint")
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines()[:2] == [
        f"lint:biome: {biome_suppressions.HEAD}",
        "  a.ts:1: biome-ignore-all",
    ]


def test_every_refusal_is_said_in_one_run(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A nested config does not hide a suppression."""
    tree.plant({
        "a.ts": f"// biome-ignore-all lint/x/y: z\n{SOURCE}",
        "apps/x/biome.json": "{}\n",
    })
    status = tree.run("lint")
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    heads = [line for line in err.splitlines() if line.startswith("lint:biome: ")]
    assert heads[:2] == [
        (
            "lint:biome: a repo declares its biome domains in a root biome.json"
            " and nowhere else"
        ),
        f"lint:biome: {biome_suppressions.HEAD}",
    ]


def test_fix_does_not_judge_suppressions(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The fixer writes; the check judges. biome's own status is the row's."""
    tree.plant({"a.ts": f"// biome-ignore-all lint/x/y: z\n{SOURCE}"})
    tree.run("fix")
    assert biome_suppressions.HEAD not in capfd.readouterr().err


@pytest.mark.parametrize("mode", ["lint", "fix"])
def test_a_tsconfig_tsc_refuses_ends_the_run_by_name(
    mode: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tracked tsconfig gone from the tree: TS5083, the compiler's own."""
    tree.plant({"a.ts": SOURCE, "apps/a/tsconfig.json": "{}\n"})
    (tree.root / "apps" / "a" / "tsconfig.json").unlink()
    status = tree.run(mode)
    out, err = capfd.readouterr()
    lines = err.splitlines()
    assert (status, out) == (1, "")
    assert lines[0] == f"{mode}:biome: apps/a/tsconfig.json does not resolve"
    assert lines[1].startswith("  error TS5083:"), err


def test_tsc_missing_ends_the_run_where_a_project_is_tracked(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Named; with no project, tsc is never asked for."""
    tree.plant({"a.ts": SOURCE, "tsconfig.json": "{}\n"})
    tree.narrow()
    status = tree.run("lint")
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        (f"lint:biome: tsc missing from the belt\n  {support.lacks('typescript')}\n"),
    )


def test_a_generator_finding_ends_the_run(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A framework the repository has and did not claim; biome never runs."""
    document: dict[str, object] = {"dependencies": {"react": "19.2.8"}}
    manifest = json.dumps(document, indent=2) + "\n"
    tree.plant({"package.json": manifest})
    status = tree.run("lint")
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines()[:2] == [
        (
            "lint:biome: a domain this repository HAS is not declared, so the belt"
            " would turn its rules off"
        ),
        '  "react" — package.json declares react',
    ]


def test_lint_clean_says_how_many_files(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The generator's line, then the count; nothing on stderr but biome's."""
    tree.plant({"a.ts": SOURCE, "b.ts": SOURCE})
    status = tree.run("lint")
    out, _err = capfd.readouterr()
    assert status == 0, out
    assert out.splitlines()[-1] == "lint:biome: clean across 2 files"
    assert out.splitlines()[0].startswith("biome-config: domains claimed: none;")


def test_lint_passes_over_a_submodule_named_for_a_source(
    as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """`three.js` is another repository's tree, never a file of this one (#3704)."""
    as_task("lint:biome")
    with trees.standing({"a.ts": SOURCE}, submodules=["three.js"]):
        status = launcher.ended(lambda: biome.main(["lint"]))
    out, err = capfd.readouterr()
    assert "three.js" not in err
    assert status == 0
    assert out.splitlines()[-1] == "lint:biome: clean across 1 files"


# A repository's own package.json, as biome formats one.
PACKAGE = """\
{
  "name": "x",
  "engines": {
    "node": ">=24"
  }
}
"""
# What biome colours its report with, and links a rule by.
ESCAPES = re.compile(r"\x1b(?:\[[0-9;]*m|\]8;;.*?\x1b\\)")
# A promise of a package's (line 8), and one of the file's own (line 9),
# neither awaited.
FLOATING = """\
import { later } from "pkg";

async function own(): Promise<number> {
  return await later();
}

export function start(): void {
  later();
  own();
}
"""


def installed(tree: Tree) -> None:
    """Put the package the file imports where an install puts it, untracked."""
    package = tree.root / "node_modules" / "pkg"
    package.mkdir(parents=True)
    manifest = {"name": "pkg", "version": "1.0.0", "types": "index.d.ts"}
    (package / "package.json").write_text(json.dumps(manifest))
    (package / "index.d.ts").write_text(
        "export declare function later(): Promise<number>;\n"
    )


def floating(capfd: pytest.CaptureFixture[str]) -> list[str]:
    """Read the lines noFloatingPromises names, on either stream.

    Returns:
        Each, once, in order.

    """
    said = ESCAPES.sub("", "".join(capfd.readouterr()))
    return sorted(set(re.findall(r"a\.ts:(\d+):\d+ .*noFloatingPromises", said)))


def test_types_finds_what_lint_cannot_know_without_the_dependencies(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The gate runs `lint` with nothing installed and `types` with it (#3550).

    `lint` leaves the rule to `types`, the file's own promise included (#3610).
    """
    tree.plant({"a.ts": FLOATING, "package.json": PACKAGE})
    assert tree.run("lint") == 0
    assert floating(capfd) == []
    installed(tree)
    assert tree.run("types") == 1
    assert floating(capfd) == ["8", "9"]


@pytest.mark.parametrize(
    ("mode", "files", "skipped"),
    [
        pytest.param(
            "lint",
            {"apps/a/package.json": PACKAGE},
            ["--skip=project", "--skip=types"],
            id="lint, a package.json",
        ),
        pytest.param("lint", {}, [], id="lint, none"),
        pytest.param(
            "lint",
            {".mise/locks/npm-x/1/package.json": "{}\n"},
            [],
            id="lint, one mise wrote for a tool",
        ),
        pytest.param("types", {"package.json": PACKAGE}, [], id="types"),
    ],
)
def test_only_lint_before_an_install_skips_the_rules_that_read_packages(
    mode: str,
    files: dict[str, str],
    skipped: list[str],
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Both biome runs of a red, the counting one and the human one (#3610)."""
    tree.plant({"a.ts": SOURCE} | files)
    installed(tree)
    runs = tree.stub(summary(errors=1), 1)
    assert tree.run(mode) == 1, capfd.readouterr().err
    started = [line.split() for line in runs.read_text().splitlines()]
    assert [[a for a in argv if a.startswith("--skip")] for argv in started] == [
        skipped,
        skipped,
    ]


def test_types_clean_says_so_as_its_own_task(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The same config, and the same count as `lint`."""
    tree.plant({"a.ts": SOURCE, "package.json": PACKAGE})
    installed(tree)
    lint = tree.run("lint")
    linted = capfd.readouterr().out
    assert (lint, tree.run("types")) == (0, 0), linted
    out = capfd.readouterr().out
    assert out == linted.replace("lint:biome:", "lint:biome-types:")


@pytest.mark.parametrize(
    "files",
    [{"a.ts": SOURCE}, {"a.ts": SOURCE, ".mise/locks/npm-x/1/package.json": "{}\n"}],
    ids=["none", "one mise wrote for a tool"],
)
def test_types_skips_where_no_package_json_is_the_repositories(
    files: dict[str, str], tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """By lint:types' own selection, which leaves mise's lock trees out."""
    tree.plant(files)
    status = tree.run("types")
    said = "lint:biome-types: no package.json tracked, skipped\n"
    assert (status, *capfd.readouterr()) == (0, said, "")


def test_types_with_nothing_installed_is_red(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """It would find what `lint` did and say no more."""
    tree.plant({"a.ts": SOURCE, "package.json": '{ "name": "x" }\n'})
    status = tree.run("types")
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines()[0] == (
        "lint:biome-types: dependencies are not installed, so their types cannot"
        " be read"
    )


def test_an_override_names_its_files_from_the_trees_top(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The config sits in a folder, and a path in it is not read from there.

    The Node project's file is one the generated config names whole.
    """
    tree.plant({
        "app/a.ts": NODE,
        "app/tsconfig.json": '{ "compilerOptions": { "types": ["node"] } }\n',
        "web/a.ts": NODE,
    })
    assert tree.run("lint") == 1
    said = ESCAPES.sub("", "".join(capfd.readouterr()))
    assert re.findall(r"(\w+)/a\.ts:\d+:\d+ .*noNodejsModules", said) == ["web"]


def test_prose_is_not_a_secret(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A Getty AAT label is clean: gitleaks is the secret scanner (#2456)."""
    tree.plant({"a.ts": 'export const a = "chasing (metalworking)";\n'})
    status = tree.run("lint")
    out, _err = capfd.readouterr()
    assert status == 0, out
    assert out.splitlines()[-1] == "lint:biome: clean across 1 files"


def test_an_exhaustive_switch_needs_no_default(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every case of a union is named, so nothing after them runs.

    A `default:` is dead code (#2995), and so is a `return` after the
    switch, which `noMixedReturns` asks for (#3228).
    """
    tree.plant({"a.ts": EXHAUSTIVE})
    status = tree.run("lint")
    out, _err = capfd.readouterr()
    assert status == 0, out
    assert out.splitlines()[-1] == "lint:biome: clean across 1 files"


def test_lint_red_counts_every_severity_and_shows_the_report(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A `debugger` statement: the human report, then the counts and remedy."""
    tree.plant({"a.ts": DEBUGGER})
    status = tree.run("lint")
    out, err = capfd.readouterr()
    assert status == 1
    assert "noDebugger" in out + err
    lines = err.splitlines()
    assert lines[-2].startswith("lint:biome: "), err
    assert lines[-2].endswith(
        "error(s), 0 warning(s), 0 info(s) — every severity fails"
    ), err
    assert lines[-1] == "  run fix:biome for what biome can write; the rest is by hand"


# A summary of each severity on its own, through a stand-in biome.
@pytest.mark.parametrize(
    ("counts", "said"),
    [
        pytest.param({"errors": 0, "warnings": 2, "infos": 0}, "0 error(s), 2", id="w"),
        pytest.param({"errors": 0, "warnings": 0, "infos": 3}, "0 error(s), 0", id="i"),
        pytest.param({"errors": 4, "warnings": 0, "infos": 0}, "4 error(s), 0", id="e"),
    ],
)
def test_a_warning_or_an_info_alone_fails(
    counts: dict[str, int],
    said: str,
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every severity fails; the second, human, run is biome's."""
    tree.plant({"a.ts": SOURCE})
    tree.stub(summary(**counts), 0)
    status = tree.run("lint")
    out, err = capfd.readouterr()
    assert status == 1
    # The reporting run says nothing; the human one is shown.
    assert out.splitlines()[-1] == "stub biome: --config-path"
    assert "--reporter" not in out
    assert err.splitlines()[0].startswith(f"lint:biome: {said} warning(s)"), err


@pytest.mark.parametrize(
    "report",
    [
        pytest.param("[]", id="not an object"),
        pytest.param('{"summary": []}', id="a summary not an object"),
        pytest.param(
            '{"summary": {"errors": 0, "warnings": 0, "infos": 0}}',
            id="a count missing",
        ),
        pytest.param(summary(errors=None), id="a null"),
        pytest.param(summary(errors=-1), id="negative"),
        pytest.param(summary(errors=True), id="a boolean"),
        pytest.param(summary(errors=1.5), id="a fraction"),
    ],
)
def test_a_summary_not_of_the_shape_read_fails_rather_than_counting_zero(
    report: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The reporter is experimental; a shape change is a finding."""
    tree.plant({"a.ts": SOURCE})
    tree.stub(report, 0)
    status = tree.run("lint")
    out, err = capfd.readouterr()
    assert status == 1
    assert "clean across" not in out
    assert err.splitlines() == [f"lint:biome: {SHAPE[0]}", *SHAPE[1:]]


@pytest.mark.parametrize("mode", ["lint", "types"])
def test_a_biome_that_exits_non_zero_and_writes_no_report_did_not_run(
    mode: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Named with biome's status, and never as a report of another shape (#3846)."""
    tree.plant({"a.ts": SOURCE, "package.json": PACKAGE})
    installed(tree)
    runs = tree.stub("", REFUSED)
    assert tree.run(mode) == 1
    assert capfd.readouterr().err.splitlines() == [
        (
            f"{biome.TASKS[mode]}: biome exited with status {REFUSED} and wrote no"
            " report, so nothing was judged"
        ),
        "  what biome said is above",
    ]
    assert len(runs.read_text().splitlines()) == 1


@pytest.mark.parametrize(
    ("report", "reason"),
    [
        pytest.param(
            "{",
            "Expecting property name enclosed in double quotes: line 1"
            " column 2 (char 1)",
            id="not JSON",
        ),
        pytest.param("\udcff", "not UTF-8: byte 0 cannot be decoded", id="not UTF-8"),
    ],
)
def test_a_report_the_loader_refuses_is_red_by_its_reason(
    report: str, reason: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The loader's reason is the finding, never a shape said in its place."""
    tree.plant({"a.ts": SOURCE})
    tree.stub(report, 0)
    status = tree.run("lint")
    out, err = capfd.readouterr()
    said = re.sub(r"\S+/report\.json: ", "REPORT: ", err)
    assert (status, said) == (
        1,
        f"lint:biome: REPORT: biome's JSON report could not be read: {reason}\n",
    )
    assert "clean across" not in out


@pytest.mark.parametrize(
    "report",
    [
        pytest.param("{", id="not JSON"),
        pytest.param("[]", id="not an object"),
        pytest.param("{}", id="no summary"),
    ],
)
def test_a_report_with_no_summary_to_read_leaves_fix_biome_s_status(
    report: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """No summary was read, so the fixer's status is biome's (#2496)."""
    tree.plant({"a.ts": SOURCE})
    tree.stub(report, REFUSED)
    assert tree.run("fix") == REFUSED
    assert not capfd.readouterr().err


@pytest.mark.parametrize("mode", ["lint", "types"])
@pytest.mark.parametrize("report", ["unread.json", "unread-beside.json"])
def test_a_file_biome_could_not_read_is_red_by_name(
    mode: str, report: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Alone, or beside a good one, where biome itself ends 0 (#3665)."""
    tree.plant({"a.ts": SOURCE, "bad.ts": SOURCE, "package.json": PACKAGE})
    installed(tree)
    runs = tree.stub((RECORDED / report).read_text(), 0)
    status = tree.run(mode)
    _out, err = capfd.readouterr()
    assert status == 1
    assert err.splitlines() == [
        f"{biome.TASKS[mode]}: biome could not read 1 file(s), so nothing judged them",
        "  bad.ts",
    ]
    assert len(runs.read_text().splitlines()) == len(("counted", "shown"))


def test_a_file_biome_could_not_read_is_what_a_fix_leaves(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The lint's to report (#2496)."""
    tree.plant({"a.ts": SOURCE, "bad.ts": SOURCE})
    tree.stub((RECORDED / "check-unread-beside.json").read_text(), 0)
    assert tree.run("fix") == 0
    out, err = capfd.readouterr()
    assert biome.NOTHING not in out
    assert not err


@pytest.mark.parametrize(
    ("mode", "report"), [("lint", "none.json"), ("fix", "check-none.json")]
)
def test_a_run_that_read_no_file_is_the_skip(
    mode: str, report: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Biome ends 1 on a lockfile alone, which it leaves as it is (#3665)."""
    tree.plant({"package-lock.json": "{}\n"})
    tree.stub((RECORDED / report).read_text(), 1)
    status = tree.run(mode)
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out.splitlines()[-1] == (
        f"{mode}:biome: nothing biome parses is tracked, skipped"
    )


def test_a_finding_and_an_unread_file_are_both_said(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Neither hides the other, and the finding's file is not called unread."""
    tree.plant({"a.ts": SOURCE, "bad.ts": SOURCE, "lint.ts": SOURCE})
    tree.stub((RECORDED / "unread-and-findings.json").read_text(), 1)
    assert tree.run("lint") == 1
    assert capfd.readouterr().err.splitlines() == [
        "lint:biome: 3 error(s), 0 warning(s), 0 info(s) — every severity fails",
        "  run fix:biome for what biome can write; the rest is by hand",
        "lint:biome: biome could not read 1 file(s), so nothing judged them",
        "  bad.ts",
    ]


def test_every_file_not_read_is_named_past_a_finding() -> None:
    """A finding between them is passed over, and ends nothing."""
    read: dict[str, object] = {"path": "a.ts"}
    listed: list[object] = [
        {"category": "fs/io", "location": {"path": "b.ts"}},
        {"category": "format", "location": read},
        {"category": "fs/io", "location": {"path": "c.ts"}},
    ]
    assert biome.unread({"diagnostics": listed}) == ["b.ts", "c.ts"]


@pytest.mark.parametrize(
    ("diagnostics", "why"),
    [
        pytest.param({}, "diagnostics is not a list", id="diagnostics"),
        pytest.param([1], "diagnostics[0] is not an object", id="one"),
        pytest.param(
            [{"category": "format"}, {"category": "fs/io"}],
            "diagnostics[1]: location is not an object",
            id="location",
        ),
        pytest.param(
            [{"category": "fs/io", "location": {}}],
            "diagnostics[0]: location.path is not a string",
            id="path",
        ),
    ],
)
def test_a_diagnostic_of_another_shape_is_refused_by_name(
    diagnostics: object, why: str
) -> None:
    """The reporter is experimental: what is not the shape read is named."""
    with pytest.raises(UndecodableError) as refused:
        biome.unread({"diagnostics": diagnostics})
    assert str(refused.value) == why


def test_the_pinned_biome_counts_what_it_could_not_read(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The recorded reports are what it writes: one run of `types`.

    The bytes that are no text are named; the file with a finding is not.
    """
    tree.plant({
        "a.ts": SOURCE,
        "bad.ts": SOURCE,
        "lint.ts": DEBUGGER,
        "package.json": PACKAGE,
    })
    installed(tree)
    (tree.root / "bad.ts").write_bytes(b"\xff\n")
    assert tree.run("types") == 1
    assert capfd.readouterr().err.endswith(
        "biome could not read 1 file(s), so nothing judged them\n  bad.ts\n"
    )


def test_a_file_changed_is_a_file_read(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Biome counts the two apart, and the count said is both."""
    tree.plant({"a.ts": SOURCE})
    tree.stub(summary(changed=2), 0)
    assert tree.run("lint") == 0
    said = "lint:biome: clean across 3 files"
    assert capfd.readouterr().out.splitlines()[-1] == said


def test_a_zero_summary_is_clean(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """Zero of each, and biome's own status is not read."""
    tree.plant({"a.ts": SOURCE})
    tree.stub(summary(), 1)
    status = tree.run("lint")
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out.splitlines()[-1] == "lint:biome: clean across 1 files"


def test_fix_writes_the_safe_fixes(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The format is rewritten in place, and the run is green."""
    tree.plant({"a.ts": NOT_FORMATTED})
    status = tree.run("fix")
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert (tree.root / "a.ts").read_text() == SOURCE


def test_fix_s_status_is_biome_s(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A fix with no summary written is the command's red, with biome's code."""
    tree.plant({"a.ts": SOURCE})
    tree.stub("", REFUSED)
    status = tree.run("fix")
    out, _err = capfd.readouterr()
    assert status == REFUSED
    assert out.splitlines()[-1] == (
        "stub biome: --config-path --write --reporter --reporter-file"
    )


def test_a_finding_left_by_fix_is_status_0(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A finding biome cannot fix: 0, and the other file rewritten (#2496)."""
    tree.plant({"a.ts": NOT_FORMATTED, "b.ts": DEBUGGER})
    status = tree.run("fix")
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert (tree.root / "a.ts").read_text() == SOURCE
    assert (tree.root / "b.ts").read_text() == DEBUGGER


def test_lint_names_only_the_file_outside_mises_trees(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The bad package.json is red; the one `mise lock` wrote is not read (#3280)."""
    mise_npm.plant(tree.root)
    mise_npm.plant(tree.root / "sub")
    tree.plant({"apps/a/package.json": '{\n  "name": "a"\n}\n'})
    status = tree.run("lint")
    said = "".join(capfd.readouterr())
    assert status == 1, said
    assert "apps/a/package.json" in said, said
    assert ".mise/locks" not in said, said


def test_a_tool_mise_locked_claims_no_domain(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The recorded package.json, for `npm:turbo`: a tool's, not a framework's."""
    package = (mise_npm.RECORDED / "package.txt").read_text()
    turbo = package.replace('"rimraf": "3.0.2"', '"turbo": "2.5.0"')
    assert turbo != package
    tree.plant({"a.ts": SOURCE, ".mise/locks/npm-turbo/2.5.0/package.json": turbo})
    status = tree.run("lint")
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines()[-1] == "lint:biome: clean across 1 files"


def test_fix_leaves_mises_trees_byte_for_byte(tree: Tree) -> None:
    """A tree not in biome's form is left as it is: the lock holds its digest."""
    mise_npm.plant(tree.root)
    package = tree.root / mise_npm.PACKAGE
    written = package.read_bytes().replace(b"\n", b"\n\n")
    package.write_bytes(written)
    tree.plant({"a.ts": NOT_FORMATTED})
    assert tree.run("fix") == 0
    assert (tree.root / "a.ts").read_text() == SOURCE
    assert package.read_bytes() == written


def test_a_config_biome_refuses_is_red(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """No generated config to read: biome writes no summary, its 1 stands."""
    tree.plant({"a.ts": NOT_FORMATTED})
    tree.as_task("fix:biome")
    assert biome.fix(tree.root / biome.CONFIG, ["a.ts"]) == 1
    assert biome.CONFIG in capfd.readouterr().err
    assert (tree.root / "a.ts").read_text() == NOT_FORMATTED


# Counts that cancel under a sign flipped still fail (#1872).
@pytest.mark.parametrize(
    ("counts", "said"),
    [
        pytest.param({"errors": 1, "warnings": 0, "infos": 1}, "1 error(s), 0", id="+"),
        pytest.param({"errors": 0, "warnings": 1, "infos": 1}, "0 error(s), 1", id="-"),
    ],
)
def test_every_severity_adds_to_the_red(
    counts: dict[str, int],
    said: str,
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The three counts are summed; none is taken from another."""
    tree.plant({"a.ts": SOURCE})
    tree.stub(summary(**counts), 0)
    status = tree.run("lint")
    _out, err = capfd.readouterr()
    assert status == 1
    assert err.splitlines()[0].startswith(f"lint:biome: {said} warning(s)"), err


def test_the_run_starts_the_biome_path_holds(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Biome is started by its bare name, found on the child's PATH."""
    tree.plant({"a.ts": SOURCE})
    tree.stub("", 0)
    tree.run("fix")
    out, _err = capfd.readouterr()
    assert "stub biome:" in out, out


@pytest.mark.parametrize("mode", ["lint", "fix"])
def test_no_biome_on_the_path_is_refused_by_name(
    mode: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The belt's one answer to a tool that cannot start, for either command."""
    tree.plant({"a.ts": SOURCE})
    tree.narrow()
    status = tree.run(mode)
    _out, err = capfd.readouterr()
    assert status == support.NOT_FOUND
    assert err == (
        f"{mode}:biome: biome: No such file or directory\n"
        f"  {support.lacks('typescript')}\n"
    )


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        pytest.param(
            ["check"],
            (
                "argument mode: invalid choice: 'check'"
                " (choose from 'lint', 'types', 'fix')"
            ),
            id="mode",
        ),
        pytest.param(
            ["lint", "--org", "x"],
            "unrecognized arguments: --org x",
            id="--org",
        ),
    ],
)
def test_a_usage_error_is_argparse_s(
    argv: list[str], said: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A mode not lint or fix, and a config handed it (#2681).

    The package reads the belt's configs from its own tree, so a flag
    naming one is refused with argparse's usage line.

    In a tree biome has nothing to read, so a parser that let one
    through would skip clean rather than touch the suite's checkout.
    """
    tree.plant({"README.md": "x\n"})
    with pytest.raises(SystemExit) as exited:
        biome.main(argv)
    assert exited.value.code == support.USAGE
    _out, err = capfd.readouterr()
    assert err.splitlines() == [
        "usage: belt biome [-h] {lint,types,fix}",
        f"belt biome: error: {said}",
    ]
