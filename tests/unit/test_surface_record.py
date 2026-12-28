"""Table tests for belt/surface_record.py: the canon's compatibility record (#3314).

Each row plants a git tree holding a small surface (a called workflow, a
policy, a file repositories include, tasks), calls the command's `main`
in this process, and asserts the exit status, every line printed and the
record's whole text.
A change to the surface is a row that edits one planted file and states
the lines the record lost and gained. A red is a refusal the launcher
writes (#2706), so those rows end `main` through `launcher.ended`.
"""

from typing import TYPE_CHECKING

import pytest

from belt import decoded, identity, launcher, surface_record

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

LINT = "lint:surface-record"
FIX = "fix:surface-record"
SKIPPED = "no tracked security/identity.toml, not the canon, skipped"
RED = (
    f"{LINT}: surface.snapshot.txt: is not what the tree defines: run"
    " `mise run fix:surface-record` and commit the file"
)

CALLED = ".github/workflows/publish.yml"
WORKFLOW = """\
on:
  workflow_call:
    inputs:
      tag:
        type: string
        required: true
      dry-run:
        type: boolean
        required: false
        default: true
    secrets:
      APP_KEY:
        required: true
      TOKEN:
permissions: {}
jobs:
  build:
    permissions:
      contents: read
    runs-on: ubuntu-26.04
"""
POLICY = '{"issuer": "x", "evidence": {"classes": {"wasm-npm": {}, "oci-image": {}}}}'
INCLUDE = """\
min_version = "2026.12.16"

[env]
BASH_ENV = "y"

[tools]
yq = "4.55.1"
"npm:pyright" = "1.1.0"
"""
SURFACE = {
    identity.DECLARATION: "",
    CALLED: WORKFLOW,
    ".github/workflows/gate.yml": "on: push\njobs: {}\n",
    "slsa/policy.json": POLICY,
    "mise/include/base.toml": INCLUDE,
    "mise/ruff.toml": "",
    "mise/tasks/ci": "",
    "mise/tasks/lint/yaml": "",
}
RECORD = """\
class oci-image
class wasm-npm
config ruff.toml
include base.toml
task ci
task lint:yaml
tool npm:pyright
tool yq
workflow publish.yml input dry-run
workflow publish.yml input tag
workflow publish.yml permissions contents:read
workflow publish.yml requires APP_KEY tag
workflow publish.yml secret APP_KEY
workflow publish.yml secret TOKEN
"""


class Planted:
    """A planted git tree the command stands in, every file of it tracked."""

    def __init__(self, tree: Path, track: support.Track) -> None:
        """Plant the surface, with no record."""
        self.tree = tree
        self.track = track
        self.write(SURFACE)

    def write(self, files: dict[str, str]) -> None:
        """Write each file, by its path, and track them all."""
        for rel, text in files.items():
            path = self.tree / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.track(self.tree)

    def edit(self, rel: str, old: str, new: str) -> None:
        """Replace one text of a planted file, which holds it once."""
        text = (self.tree / rel).read_text()
        assert text.count(old) == 1
        self.write({rel: text.replace(old, new)})

    def remove(self, rel: str) -> None:
        """Take one file out of the tree and the index."""
        (self.tree / rel).unlink()
        self.track(self.tree)


def moved() -> tuple[set[str], set[str]]:
    """Compare the derivation of the tree stood in with RECORD.

    Returns:
        The lines RECORD holds and the tree no longer defines, and the
        lines the tree defines and RECORD lacks.

    """
    before = set(RECORD.splitlines())
    after = set(surface_record.derived().splitlines())
    return before - after, after - before


@pytest.fixture
def planted(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Planted:
    """Give each row its own tree, stood in, as lint:surface-record.

    Returns:
        The row's Planted.

    """
    as_task(LINT)
    monkeypatch.chdir(tmp_path)
    return Planted(tmp_path, track)


def test_fix_writes_a_line_of_each_kind(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The whole record: every kind of line, sorted, and nothing else.

    A workflow nothing calls and a variable an included file sets have
    no line, and a task's file is no config.
    """
    assert surface_record.main(["fix"]) == 0
    assert capfd.readouterr() == (f"{FIX}: surface.snapshot.txt written\n", "")
    assert (planted.tree / surface_record.RECORD).read_text() == RECORD


def test_the_derived_record_is_clean(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The tracked record is the derivation: the count, and nothing red."""
    planted.write({surface_record.RECORD: RECORD})
    assert launcher.ended(lambda: surface_record.main(["lint"])) == 0
    assert capfd.readouterr() == (f"{LINT}: 14 line(s), each one derived\n", "")


@pytest.mark.parametrize(
    ("record", "detail"),
    [
        pytest.param(
            RECORD.replace("task ci\n", ""), ["  missing: task ci"], id="lacks a line"
        ),
        pytest.param(
            RECORD.replace("tool yq\n", "tool jq\ntool yq\n"),
            ["  left over: tool jq"],
            id="a line the tree does not define",
        ),
        pytest.param(
            RECORD.replace("task lint:yaml\n", "task lint:yml\n"),
            ["  left over: task lint:yml", "  missing: task lint:yaml"],
            id="another name",
        ),
        pytest.param(
            RECORD.replace("task ci\n", "task ci\ntask ci\n"),
            ["  left over: task ci"],
            id="a line twice",
        ),
    ],
)
def test_a_record_that_differs_is_red_by_line(
    record: str,
    detail: list[str],
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each line missing or left over is named, and no other."""
    planted.write({surface_record.RECORD: record})
    assert launcher.ended(lambda: surface_record.main(["lint"])) == 1
    out, err = capfd.readouterr()
    assert (out, err.splitlines()) == ("", [RED, *detail])


def test_an_untracked_record_holds_no_line(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A record on disk that git does not track: every line is missing."""
    (planted.tree / surface_record.RECORD).write_text(RECORD)
    assert launcher.ended(lambda: surface_record.main(["lint"])) == 1
    out, err = capfd.readouterr()
    missing = [f"  missing: {line}" for line in RECORD.splitlines()]
    assert (out, err.splitlines()) == ("", [RED, *missing])


def test_a_renamed_task_removes_a_line_of_the_record(planted: Planted) -> None:
    """The regression line of #3314: a task renamed loses its line."""
    planted.remove("mise/tasks/lint/yaml")
    planted.write({"mise/tasks/lint/yml": ""})
    assert moved() == ({"task lint:yaml"}, {"task lint:yml"})


@pytest.mark.parametrize(
    ("edit", "lost", "gained"),
    [
        pytest.param(
            (
                CALLED,
                "    secrets:\n",
                "      ref:\n        required: true\n    secrets:\n",
            ),
            {"workflow publish.yml requires APP_KEY tag"},
            {
                "workflow publish.yml input ref",
                "workflow publish.yml requires APP_KEY ref tag",
            },
            id="one more required input",
        ),
        pytest.param(
            (
                CALLED,
                "    secrets:\n",
                "      ref:\n        type: string\n    secrets:\n",
            ),
            set(),
            {"workflow publish.yml input ref"},
            id="one more optional input",
        ),
        pytest.param(
            (CALLED, "        default: true\n", "        default: false\n"),
            set(),
            set(),
            id="an optional input's default",
        ),
        pytest.param(
            (CALLED, "      TOKEN:\n", ""),
            {"workflow publish.yml secret TOKEN"},
            set(),
            id="a secret removed",
        ),
        pytest.param(
            (CALLED, "      contents: read\n", "      contents: write\n"),
            {"workflow publish.yml permissions contents:read"},
            {"workflow publish.yml permissions contents:write"},
            id="a grant raised",
        ),
        pytest.param(
            ("slsa/policy.json", '"wasm-npm": {}, ', ""),
            {"class wasm-npm"},
            set(),
            id="a class removed",
        ),
        pytest.param(
            ("mise/include/base.toml", 'yq = "4.55.1"\n', ""),
            {"tool yq"},
            set(),
            id="a tool removed",
        ),
        pytest.param(
            ("mise/include/base.toml", 'yq = "4.55.1"', 'yq = "4.56.0"'),
            set(),
            set(),
            id="a tool's version",
        ),
    ],
)
def test_a_change_to_the_surface_moves_its_lines(
    edit: tuple[str, str, str], lost: set[str], gained: set[str], planted: Planted
) -> None:
    """What each change takes from the record and adds to it."""
    planted.edit(*edit)
    assert moved() == (lost, gained)


def test_a_config_removed_loses_its_line(planted: Planted) -> None:
    """A file taken out of `mise/`."""
    planted.remove("mise/ruff.toml")
    assert moved() == ({"config ruff.toml"}, set())


def test_an_included_file_renamed_keeps_its_tools(planted: Planted) -> None:
    """The name a repository's `mise.toml` states is the line that moves."""
    planted.remove("mise/include/base.toml")
    planted.write({"mise/include/belt.toml": INCLUDE})
    assert moved() == ({"include base.toml"}, {"include belt.toml"})


@pytest.mark.parametrize(
    ("on", "lines"),
    [
        pytest.param("on: workflow_call\n", ["requires"], id="the trigger alone"),
        pytest.param(
            "on: [push, workflow_call]\n", ["requires"], id="a list of triggers"
        ),
        pytest.param(
            "on:\n  workflow_call:\n",
            ["requires"],
            id="a trigger with nothing under it",
        ),
        pytest.param(
            "on:\n  workflow_call:\n    inputs:\n    secrets:\n",
            ["requires"],
            id="inputs and secrets with nothing under them",
        ),
        pytest.param(
            "on:\n  workflow_call:\n    inputs:\n      a:\n        required: true\n",
            ["input a", "requires a"],
            id="its first required input changes the line",
        ),
        pytest.param("on:\n  push:\n", [], id="not called"),
    ],
)
def test_every_form_of_the_trigger_is_read(
    on: str, lines: list[str], planted: Planted
) -> None:
    """A call that requires nothing, or needs no grant, has its lines still."""
    planted.write({"w.yml": f"{on}jobs: {{}}\n"})
    found = surface_record.workflow_lines("w.yml")
    held = [*lines, "permissions"] if lines else []
    assert found == [f"workflow w.yml {line}" for line in held]


@pytest.mark.parametrize(
    ("top", "jobs", "line"),
    [
        pytest.param(
            "{}",
            [
                "{contents: read}",
                "{packages: write, contents: write}",
                "{contents: read}",
            ],
            " contents:write packages:write",
            id="the highest over the jobs, sorted by scope",
        ),
        pytest.param(
            "{contents: read, id-token: write}",
            ["{checks: read}", ""],
            " checks:read contents:read id-token:write",
            id="a job that states none holds the workflow's",
        ),
        pytest.param(
            "{contents: write}",
            ["{contents: read}", "{}"],
            " contents:read",
            id="a job's own replace the workflow's",
        ),
        pytest.param(
            "{}",
            ["{contents: none, checks: read}", "{contents: none}"],
            " checks:read",
            id="a scope granted to no job",
        ),
        pytest.param(
            "{}",
            ["{contents: none}", "{contents: read}"],
            " contents:read",
            id="a scope one job is refused and another granted",
        ),
        pytest.param("{}", [""], "", id="nothing needed"),
    ],
)
def test_the_permissions_line_is_what_a_caller_must_grant(
    top: str, jobs: list[str], line: str, planted: Planted
) -> None:
    """The highest level of each scope over the jobs, on one line."""
    body = "".join(
        f"  j{i}:\n    runs-on: x\n{f'    permissions: {held}\n' if held else ''}"
        for i, held in enumerate(jobs)
    )
    planted.write({"w.yml": f"on: workflow_call\npermissions: {top}\njobs:\n{body}"})
    assert surface_record.workflow_lines("w.yml") == [
        "workflow w.yml requires",
        f"workflow w.yml permissions{line}",
    ]


@pytest.mark.parametrize("half", ["fix", "lint"])
@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            (
                CALLED,
                "on:\n  workflow_call:\n    inputs: [tag]\n",
                "inputs is not an object",
            ),
            id="inputs a list",
        ),
        pytest.param(
            (
                CALLED,
                "on: workflow_call\njobs:\n  a:\n    permissions: {}\n  b: {}\n",
                "jobs.b states no permissions, and neither does the workflow",
            ),
            id="permissions stated at neither level",
        ),
        pytest.param(
            ("slsa/policy.json", "[]", "the document is not an object"), id="no policy"
        ),
        pytest.param(
            ("slsa/policy.json", "{}", "evidence is not an object"), id="no evidence"
        ),
        pytest.param(
            (
                "slsa/policy.json",
                '{"evidence": {}}',
                "evidence.classes is not an object",
            ),
            id="no classes",
        ),
        pytest.param(
            ("mise/include/base.toml", "tools = 1\n", "tools is not an object"),
            id="no tools",
        ),
    ],
)
def test_a_source_that_cannot_be_read_is_red_by_its_file(
    half: str,
    row: tuple[str, str, str],
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Either half ends on it, and the fixer writes nothing."""
    source, text, why = row
    planted.write({source: text})
    assert launcher.ended(lambda: surface_record.main([half])) == 1
    assert capfd.readouterr() == ("", f"{LINT}: {source}: {why}\n")
    assert not (planted.tree / surface_record.RECORD).exists()


def test_a_refusal_carries_its_source(planted: Planted) -> None:
    """The error itself holds the words and the file."""
    planted.write({"slsa/policy.json": "{}"})
    with pytest.raises(decoded.UndecodableError) as refused:
        surface_record.derived()
    assert (str(refused.value), refused.value.subject) == (
        "evidence is not an object",
        "slsa/policy.json",
    )


@pytest.mark.parametrize(("half", "task"), [("fix", FIX), ("lint", LINT)])
def test_a_tree_that_is_not_the_canon_is_skipped(
    half: str,
    task: str,
    planted: Planted,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No tracked identity: a skip by name, and nothing written."""
    as_task(task)
    planted.remove(identity.DECLARATION)
    assert surface_record.main([half]) == 0
    assert capfd.readouterr() == (f"{task}: {SKIPPED}\n", "")
    assert not (planted.tree / surface_record.RECORD).exists()


@pytest.mark.parametrize(
    ("argv", "why"),
    [
        pytest.param(
            [], "the following arguments are required: {fix,lint}", id="no half"
        ),
        pytest.param(
            ["check"],
            "argument {fix,lint}: invalid choice: 'check' (choose from 'fix', 'lint')",
            id="another half",
        ),
    ],
)
def test_no_such_half_is_a_usage_error(
    argv: list[str], why: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Neither half named: argparse's 2, naming the halves as the help does."""
    with pytest.raises(SystemExit) as ended:
        surface_record.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines()[-1] == f"belt surface-record: error: {why}"
