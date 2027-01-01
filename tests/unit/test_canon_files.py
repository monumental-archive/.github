"""fix:canon-files and lint:canon-files, belt/canon_files.py in process (#3442).

Each row plants a repository, tracked, with a `.github/canon.toml` and
the files it holds, stands in it, and calls the command's `main` as the
launcher ends it. The masters are the delivered ones, read through the
package: `workflow-templates/` and `scaffold/`. Every rendering passing
yamllint and arbitre is tests/repo/test_canon_files.py's.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    canon_files,
    decoded,
    identity,
    launcher,
    mise_config,
    project_licence,
    workflow_yaml,
)
from belt.tree import ROOT
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

FIX = "fix:canon-files"
LINT = "lint:canon-files"
VALUES = ".github/canon.toml"
CANON = "monumental-archive/.github"
SHA = "a" * 40
PIN = f"{SHA} # v1.2.3"
# Every master, with what its table has to hold.
MASTERS = {
    "ci.yml": "",
    "continuous.yml": "",
    "deep-tests.yml": "",
    "dependencies.yml": "",
    "dependency-review.yml": "",
    "level.yml": 'tracks = "source"\n',
    "mutants.yml": "",
    "own-audits.yml": "",
    "public-api.yml": "",
    "publish.yml": 'classes = "rust-crate"\n',
    "records.yml": "",
    "release.yml": "",
    "scorecard.yml": "",
    "security-release.yml": "",
    "source-attest.yml": "",
}
# The files the canon writes that are no workflow.
OTHERS = [
    canon_files.ATTRIBUTION,
    canon_files.SETTINGS,
    ".editorconfig",
    ".github/CODEOWNERS",
    ".miserc.toml",
    "CLAUDE.md",
    "lefthook.yml",
    "mise.linux.toml",
    "mise.toml",
    "renovate.json",
]
EMPTY = 'default-branch = "trunk"\n\n[workflows]\n'
GATE = 'default-branch = "trunk"\n\n[workflows."ci.yml"]\n'
# The four lines edtf's gate stub opened with on 2026-12-28.
STALE = """\
# The org gate. This stub is a repo's entire CI obligation: everything else
# (linters, versions, enforcement) arrives via the shared workflow and the
# toolbelt it pins. Update the SHA when moving to a newer gate; once the
# .github repo cuts releases, Renovate manages this pin like any other.
"""
CALL = "jobs:\n  a:\n    uses: {uses}@" + PIN + "\n"


def of(uses: str) -> str:
    """Write a workflow of one job, calling one workflow.

    Returns:
        Its text.

    """
    return CALL.format(uses=uses)


class Tree:
    """A planted repository the row stands in, and the command run there."""

    def __init__(
        self,
        root: Path,
        env: dict[str, str],
        capfd: pytest.CaptureFixture[str],
        as_task: Callable[[str], None],
    ) -> None:
        """Make `root` a repository."""
        self.root = root
        self.env = env
        self.capfd = capfd
        self.as_task = as_task
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the tree."""
        subprocess.run(["git", *args], cwd=self.root, env=self.env, check=True)

    def plant(self, name: str, text: str) -> None:
        """Write one file and track it."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.git("add", "--", name)

    def read(self, name: str) -> str:
        """Read one file.

        Returns:
            Its text.

        """
        return (self.root / name).read_text()

    def run(self, half: str) -> tuple[int, str, str]:
        """Run one half as its task does, ended as the launcher ends it.

        Returns:
            Its status, stdout and stderr.

        """
        self.as_task(f"{half}:canon-files")
        status = launcher.ended(lambda: canon_files.main([half]))
        return status, *self.capfd.readouterr()

    def adopt(self, values: str) -> None:
        """Plant the values, write every file from them, and track it all."""
        self.plant(VALUES, values)
        assert self.run("fix")[0] == 0
        self.git("add", "-A")

    def refused(self) -> str:
        """Run both halves on values that are refused, alike.

        Returns:
            What each says of the values file, its task left off.

        """
        said: list[str] = []
        for half in ("fix", "lint"):
            status, out, err = self.run(half)
            assert (status, out) == (1, "")
            said.append(err.removeprefix(f"{half}:canon-files: {VALUES}: "))
        assert said[0] == said[1]
        assert not (self.root / ".miserc.toml").exists()
        return said[0]


@pytest.fixture
def tree(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> Tree:
    """Give each row its own repository, and stand in it.

    Returns:
        The row's tree.

    """
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.chdir(root)
    return Tree(root, env(tmp_path), capfd, as_task)


def master(name: str) -> str:
    """Read a workflow's master.

    Returns:
        Its text.

    """
    return (canon_files.TEMPLATES / name).read_text()


def scaffold(name: str) -> str:
    """Read another file's master.

    Returns:
        Its text.

    """
    return (canon_files.SCAFFOLD / name).read_text()


def uncommented(text: str) -> list[str]:
    """Drop a workflow's comment lines.

    Returns:
        The lines left.

    """
    return [line for line in text.splitlines() if not line.lstrip().startswith("#")]


# A workflow's rendering.
def test_the_rows_name_every_master() -> None:
    """MASTERS is the masters: none is added with no row."""
    assert list(MASTERS) == list(canon_files.masters())


@pytest.mark.parametrize("name", [name for name in MASTERS if not MASTERS[name]])
def test_a_workflow_with_no_inputs_is_its_master(tree: Tree, name: str) -> None:
    """An empty table: the master, with no `with:`, on the named branch."""
    tree.adopt(f'default-branch = "trunk"\n[workflows."{name}"]\n')
    text = tree.read(f".github/workflows/{name}")
    head = (
        "---\n# Generated by `mise run fix` from the canon's"
        f" workflow-templates/{name}; edit .github/canon.toml instead.\n#\n"
    )
    assert text.startswith(head)
    kept = canon_files.CALL.sub(r"\1", master(name))
    assert "---\n" + text.removeprefix(head) == kept.replace("$default-branch", "trunk")
    assert tree.run("lint") == (
        0,
        f"{LINT}: 11 file(s) are the canon's rendering\n",
        "",
    )


@pytest.mark.parametrize(
    ("name", "table", "inputs"),
    [
        (
            "continuous.yml",
            'smoke-test = "scripts/a: b"\n',
            {"smoke-test": "scripts/a: b"},
        ),
        # An input is no part of the master, whatever it holds (#3655).
        (
            "continuous.yml",
            'smoke-test = "echo $default-branch"\n',
            {"smoke-test": "echo $default-branch"},
        ),
        ("level.yml", 'tracks = "source"\n', {"tracks": "source"}),
        ("level.yml", f"tracks = {2**53 - 1}\n", {"tracks": 2**53 - 1}),
        ("level.yml", f"tracks = {1 - 2**53}\n", {"tracks": 1 - 2**53}),
        (
            "publish.yml",
            'classes = "rust-crate"\nmint-doi = true\npg-majors = 18\n',
            {"classes": "rust-crate", "mint-doi": True, "pg-majors": 18},
        ),
    ],
)
def test_a_workflows_inputs_are_the_tables(
    tree: Tree, name: str, table: str, inputs: dict[str, object]
) -> None:
    """The calling job's `with:` is the table, and nothing else moves."""
    tree.adopt(f'default-branch = "main"\n[workflows."{name}"]\n{table}')
    path = f".github/workflows/{name}"
    jobs = workflow_yaml.jobs(workflow_yaml.document(path))
    (job,) = jobs.values()
    assert job.pop("with") == inputs
    want = workflow_yaml.jobs(workflow_yaml.document(canon_files.TEMPLATES / name))
    for each in want.values():
        del each["with"]
    assert jobs == want
    assert tree.run("lint")[0] == 0


def test_the_inputs_follow_the_line_that_calls(tree: Tree) -> None:
    """The block as text: under `uses:`, a long value on a line of its own."""
    targets = ",".join(["x86_64-unknown-linux-musl"] * 4)
    tree.adopt(
        'default-branch = "main"\n[workflows."publish.yml"]\n'
        f'# why these\nclasses = "rust-crate"\nbinary-targets = "{targets}"\n'
    )
    lines = uncommented(tree.read(".github/workflows/publish.yml"))
    at = lines.index("    with:")
    assert lines[at - 1].startswith(f"    uses: {CANON}/.github/workflows/publish.yml@")
    assert lines[at + 1 : at + 5] == [
        "      classes: rust-crate",
        "      binary-targets: >-",
        f"        {targets}",
        "    permissions:",
    ]


# The pin.
@pytest.mark.parametrize("name", ["gate.yml", "ci.yml"])
def test_the_trees_own_pin_is_kept(tree: Tree, name: str) -> None:
    """Every canon pin is the gate stub's, and no other pin is touched."""
    tree.plant(".github/workflows/a.yml", of("other/repo/.github/workflows/ci.yml"))
    tree.plant(f".github/workflows/{name}", of(f"{CANON}/.github/workflows/ci.yml"))
    tree.adopt(f'{GATE}[workflows."scorecard.yml"]\n')
    text = tree.read(".github/workflows/scorecard.yml")
    assert [line.partition("@")[2] for line in text.splitlines() if CANON in line] == [
        PIN,
        PIN,
    ]
    assert text.count("actions/checkout@") == 2
    assert f"checkout@{SHA}" not in text
    gate = tree.read(".github/workflows/ci.yml")
    assert f"    uses: {CANON}/.github/workflows/ci.yml@{PIN}\n" in gate


def test_an_untracked_stub_is_no_pin(tree: Tree) -> None:
    """A stray the hooks would not read chooses nothing: the master's stands."""
    stray = tree.root / ".github/workflows/ci.yml"
    stray.parent.mkdir(parents=True)
    stray.write_text(of(f"{CANON}/.github/workflows/ci.yml"))
    tree.adopt(GATE)
    (uses,) = [line for line in master("ci.yml").splitlines() if "    uses: " in line]
    assert uses in tree.read(".github/workflows/ci.yml").splitlines()


def test_a_tracked_stub_gone_from_disk_is_passed_over(tree: Tree) -> None:
    """The next gate stub's pin is read, not a refusal."""
    tree.plant(".github/workflows/a.yml", of(f"{CANON}/.github/workflows/ci.yml"))
    (tree.root / ".github/workflows/a.yml").unlink()
    tree.plant(".github/workflows/ci.yml", of(f"{CANON}/.github/workflows/ci.yml"))
    tree.plant(VALUES, GATE)
    assert tree.run("fix")[0] == 0
    assert f"@{PIN}\n" in tree.read(".github/workflows/ci.yml")


# The other files.
def test_a_repository_with_none_of_them_gets_each(tree: Tree) -> None:
    """Every file written and named, the second run writing none."""
    tree.plant(VALUES, EMPTY)
    last = f"{FIX}: 10 file(s) are the canon's rendering\n"
    wrote = "".join(f"{FIX}: wrote {name}\n" for name in OTHERS)
    assert tree.run("fix") == (0, wrote + last, "")
    assert tree.run("fix") == (0, last, "")
    for name in OTHERS:
        # The one master the marker is not written in.
        if name != ".editorconfig":
            assert tree.read(name) == scaffold(name)
    marker = canon_files.MARKER
    assert tree.read(".editorconfig") == f"{scaffold('.editorconfig')}\n{marker}\n"


def test_sections_below_the_marker_are_kept(tree: Tree) -> None:
    """What `.editorconfig` holds below the marker stays; above it, the master."""
    own = f"\n# Ours.\n[*.sql]\nindent_size = 4\n{canon_files.MARKER}\n# So is this.\n"
    tree.plant(".editorconfig", f"root = false\n\n{canon_files.MARKER}\n{own}")
    tree.adopt(EMPTY)
    want = f"{scaffold('.editorconfig')}\n{canon_files.MARKER}\n{own}"
    assert tree.read(".editorconfig") == want
    assert tree.run("lint")[0] == 0


def test_a_marker_that_is_the_last_line_needs_no_line_break(tree: Tree) -> None:
    """A file whose last line is the marker has one, however it ends (#3655)."""
    tree.plant(".editorconfig", f"root = false\n\n{canon_files.MARKER}")
    tree.adopt(EMPTY)
    want = f"{scaffold('.editorconfig')}\n{canon_files.MARKER}\n"
    assert tree.read(".editorconfig") == want


@pytest.mark.parametrize(
    "held", ["root = true\n", f"root = true\n# {canon_files.MARKER}, or not\n"]
)
def test_an_editorconfig_with_no_marker_is_left_and_the_others_written(
    tree: Tree, held: str
) -> None:
    """Nothing says which lines are the repository's: that file alone is left."""
    why = (
        ".editorconfig: has no line that says where the repository's own part"
        " starts\n"
        "  put this one above it, or at the end where it has none:\n"
        f"  {canon_files.MARKER}\n"
    )
    tree.plant(VALUES, EMPTY)
    tree.plant(".editorconfig", held)
    wrote = [f"{FIX}: wrote {name}\n" for name in OTHERS]
    wrote[OTHERS.index(".editorconfig")] = f"{FIX}: {why}"
    last = f"{FIX}: 9 file(s) are the canon's rendering\n"
    said = "".join([*wrote, last])
    assert tree.run("fix") == (0, said, "")
    assert tree.read(".editorconfig") == held
    tree.git("add", "-A")
    assert tree.run("lint") == (1, "", f"{LINT}: {why}")
    tree.plant(".miserc.toml", scaffold(".miserc.toml") + "x = 1\n")
    status, out, err = tree.run("lint")
    assert (status, out) == (1, "")
    assert err.startswith(
        f"{LINT}: {why}{LINT}: .miserc.toml: is not the canon's rendering of it:"
    )


# What the canon writes of a repository's own config (#3860).
INCLUDE = f"git::https://github.com/{CANON}.git//mise/include"
TASKS = f"git::https://github.com/{CANON}.git//mise/tasks"
STUB = of(f"{CANON}/.github/workflows/ci.yml")
MISE = f"""\
include = [
  "{INCLUDE}/base.toml?ref={{sha}}", # {{version}}
]
task_config.includes = [
  "{TASKS}?ref={{sha}}", # {{version}}
  "mise-tasks",
]

{canon_files.MARKER}
"""


def includes(name: str) -> tuple[list[str], list[str]]:
    """Read what a mise config includes, as mise decodes it.

    Returns:
        The entries of its `include`, and those of its task includes.

    """
    config = mise_config.read(Path(name))
    return config.include, config.task_includes


def test_the_includes_are_written_from_the_gate_stubs_pin(tree: Tree) -> None:
    """Another commit than the stub's is red, and the fixer writes the stub's."""
    tree.plant(".github/workflows/ci.yml", STUB)
    tree.adopt(GATE)
    stale = MISE.format(sha="b" * 40, version="v1.2.2")
    tree.plant("mise.toml", stale)
    status, _, err = tree.run("lint")
    assert status == 1
    assert err.startswith(
        f"{LINT}: mise.toml: is not the canon's rendering of it: run mise run"
        " fix:canon-files\n"
    )
    assert tree.run("fix")[0] == 0
    assert [line for line in tree.read("mise.toml").splitlines() if CANON in line] == [
        f'  "{INCLUDE}/base.toml?ref={SHA}", # v1.2.3',
        f'  "{TASKS}?ref={SHA}", # v1.2.3',
    ]
    assert tree.run("lint")[0] == 0


def test_the_first_run_pins_the_includes_at_the_stub_it_writes(
    tree: Tree,
) -> None:
    """One run: the pin is the gate stub's that it writes, the master's own."""
    tree.adopt(GATE)
    pinned = canon_files.named(master("ci.yml"), CANON)
    assert pinned is not None
    sha, _, version = pinned.partition(" # ")
    assert f'{TASKS}?ref={sha}", # {version}\n' in tree.read("mise.toml")
    assert tree.run("lint")[0] == 0


@pytest.mark.parametrize(
    ("pin", "written"),
    [
        (f"{SHA} # v1.2.3 # why", f'?ref={SHA}", # v1.2.3\n'),
        # lint:canon-pins is red on this gate stub.
        (SHA, f"{canon_files.UNPINNED}\n"),
    ],
    ids=["more after the version", "no version"],
)
def test_the_version_is_the_first_word_of_the_pins_comment(
    pin: str, written: str
) -> None:
    """What else the comment holds is no part of it; the master's with none."""
    text = canon_files.at(scaffold("mise.toml"), pin)
    lines = [line for line in text.splitlines(keepends=True) if "?ref=" in line]
    assert [line[line.index("?ref=") :] for line in lines] == [written] * 2


@pytest.mark.parametrize(
    "own",
    [
        pytest.param("", id="nothing"),
        pytest.param('min_version = "2026.12.1"\n', id="a root key"),
        pytest.param('\n# Ours.\n[env]\nA = "b"  # c\n\n\n', id="a table"),
        pytest.param('x = 1\n[tasks.a]\nmise_env = "rust"', id="no last line break"),
    ],
)
def test_what_a_mise_config_has_below_the_marker_is_kept(tree: Tree, own: str) -> None:
    """Byte for byte, and mise includes what it did."""
    tree.plant(".github/workflows/ci.yml", STUB)
    held = MISE.format(sha=SHA, version="v1.2.3") + own
    tree.plant("mise.toml", held)
    before = includes("mise.toml")
    tree.adopt(GATE)
    text = tree.read("mise.toml")
    above, _, below = text.partition(f"{canon_files.MARKER}\n")
    assert below == own
    assert above != held.partition(canon_files.MARKER)[0]
    assert includes("mise.toml") == before
    mine = decoded.load_toml(own.encode())
    whole = decoded.load_toml(text.encode())
    assert {key: whole[key] for key in mine} == mine
    assert whole.keys() - mine.keys() == {"include", "task_config"}


def test_an_environments_config_is_written_where_it_is_tracked(tree: Tree) -> None:
    """An empty one gets its master whole; no other is written, nor one of its own."""
    tree.plant(".github/workflows/ci.yml", STUB)
    tree.plant("mise.rust.toml", "")
    tree.plant("mise.pypi.toml", f'{canon_files.MARKER}\n[tools]\na = "1"\n')
    tree.plant("mise.own.toml", "[tools]\n")
    (tree.root / "mise.go.toml").write_text("")
    tree.plant(VALUES, GATE)
    assert tree.run("fix")[0] == 0
    pinned = f'?ref={SHA}", # v1.2.3'
    assert tree.read("mise.rust.toml") == scaffold("mise.rust.toml").replace(
        '?ref=<sha>", # vX.Y.Z', pinned
    )
    assert includes("mise.pypi.toml") == ([f"{INCLUDE}/pypi.toml?ref={SHA}"], [])
    assert tree.read("mise.pypi.toml").endswith(
        f'\n{canon_files.MARKER}\n[tools]\na = "1"\n'
    )
    assert tree.read("mise.own.toml") == "[tools]\n"
    assert not tree.read("mise.go.toml")
    assert not (tree.root / "mise.sql.toml").exists()


def test_every_environments_master_is_the_canons_to_its_marker() -> None:
    """Root keys alone above it: a table there would take the repository's keys."""
    paths = sorted(canon_files.SCAFFOLD.glob("mise.*.toml"))
    names = [path.name for path in paths if path.name not in canon_files.RENDERED]
    assert {"mise.pgrx.toml", "mise.rust.toml"} <= {*names}
    for name in ("mise.toml", *names):
        above, marker, _ = scaffold(name).partition(f"\n{canon_files.MARKER}\n")
        assert marker, name
        assert not [line for line in above.splitlines() if line.startswith("[")], name


@pytest.mark.parametrize("name", ["mise.toml", "mise.rust.toml"])
def test_a_mise_config_with_no_marker_is_refused_by_name(tree: Tree, name: str) -> None:
    """The line to add is named, and the file is left as it is."""
    held = '[tools]\nrust = "1.90.0"\n'
    tree.plant(name, held)
    tree.adopt(EMPTY)
    assert tree.read(name) == held
    assert tree.run("lint") == (
        1,
        "",
        (
            f"{LINT}: {name}: has no line that says where the repository's own"
            " part starts\n"
            "  put this one above it, or at the end where it has none:\n"
            f"  {canon_files.MARKER}\n"
        ),
    )


# A repository's renovate.json (#3884).
def test_a_repository_keeps_its_own_renovate_rules(tree: Tree) -> None:
    """Every byte, and the version its preset is at, whatever the gate's pin."""
    held = (
        '{ "packageRules": [\n'
        '    {"matchPackageNames": ["postgres"], "dependencyDashboardApproval": true}\n'
        f'  ],\n  "extends": ["config:base", "github>{CANON}#v0.9.0"] }}'
    )
    tree.plant(".github/workflows/ci.yml", STUB)
    tree.plant("renovate.json", held)
    tree.adopt(GATE)
    assert tree.read("renovate.json") == held
    assert tree.run("lint")[0] == 0


def test_a_repository_with_no_renovate_json_gets_the_master(tree: Tree) -> None:
    """At the master's version: Renovate moves it, and not the gate's pin."""
    tree.plant(".github/workflows/ci.yml", STUB)
    tree.adopt(GATE)
    assert tree.read("renovate.json") == scaffold("renovate.json")
    assert tree.run("lint")[0] == 0


@pytest.mark.parametrize(
    "held",
    [
        pytest.param("{}\n", id="no extends"),
        pytest.param('{"extends": ["config:base", 1]}\n', id="another preset"),
        pytest.param(f'{{"extends": ["github>{CANON}"]}}\n', id="no version"),
        pytest.param(f'{{"extends": ["github>{CANON}#main"]}}\n', id="a branch"),
        pytest.param(f'{{"extends": ["github>{CANON}:x#v1.2.3"]}}\n', id="a file"),
        pytest.param(
            f'{{"packageRules": [{{"extends": ["github>{CANON}#v1.2.3"]}}]}}\n',
            id="in a rule",
        ),
    ],
)
def test_a_renovate_json_without_the_canons_preset_is_refused_by_name(
    tree: Tree, held: str
) -> None:
    """The line to add is named, and the file is left as it is."""
    (preset,) = re.findall(r'"github>[^"]+"', scaffold("renovate.json"))
    why = (
        "renovate.json: does not extend the canon's preset\n"
        "  add this to its `extends`:\n"
        f"  {preset}\n"
    )
    tree.plant("renovate.json", held)
    tree.plant(VALUES, EMPTY)
    status, out, err = tree.run("fix")
    assert (status, err) == (0, "")
    assert f"{FIX}: {why}{FIX}: 9 file(s) are the canon's rendering\n" in out
    assert tree.read("renovate.json") == held
    tree.git("add", "-A")
    assert tree.run("lint") == (1, "", f"{LINT}: {why}")


@pytest.mark.parametrize(
    ("held", "said"),
    [
        ("{", "Expecting property name enclosed in double quotes: line 1 column 2"),
        ("[]\n", "the document is not an object\n"),
        ('{"extends": "x"}\n', "extends is not a list\n"),
    ],
)
def test_a_renovate_json_that_cannot_be_read_is_refused(
    tree: Tree, held: str, said: str
) -> None:
    """By its file, in either half, and nothing is written."""
    tree.plant(VALUES, EMPTY)
    tree.plant("renovate.json", held)
    for half in ("fix", "lint"):
        status, out, err = tree.run(half)
        assert (status, out) == (1, "")
        assert err.startswith(f"{half}:canon-files: renovate.json: {said}")
    assert not (tree.root / ".miserc.toml").exists()


def test_the_version_lefthook_names_is_kept(tree: Tree) -> None:
    """The master at the version the held file names, whatever the gate's pin."""
    tree.plant("lefthook.yml", "remotes:\n  - ref: v1.2.3\n")
    tree.adopt(EMPTY)
    want = [
        "    ref: v1.2.3" if line.startswith("    ref: ") else line
        for line in scaffold("lefthook.yml").splitlines()
    ]
    assert want != scaffold("lefthook.yml").splitlines()
    assert tree.read("lefthook.yml").splitlines() == want


SECTION = "## Code standard\n"


@pytest.mark.parametrize(
    ("held", "before", "after"),
    [
        pytest.param(
            f"# CLAUDE.md\n\nOurs.\n\n{SECTION}\nOld.\n\n### More\n\n## Next\n\nIt.\n",
            "# CLAUDE.md\n\nOurs.\n\n",
            "\n## Next\n\nIt.\n",
            id="between",
        ),
        pytest.param(
            f"# CLAUDE.md\n\n{SECTION}\nOld.\n\n# Top\n",
            "# CLAUDE.md\n\n",
            "\n# Top\n",
            id="before a higher heading",
        ),
        pytest.param(f"Ours.\n\n{SECTION}Old.\n", "Ours.\n\n", "", id="last"),
        pytest.param(f"Ours.\n\n{SECTION}Old.", "Ours.\n\n", "", id="last line cut"),
        pytest.param(f"Ours.\n\n{SECTION.strip()}", "Ours.\n\n", "", id="heading cut"),
        pytest.param(
            "# CLAUDE.md\n\nOurs.\n", "# CLAUDE.md\n\nOurs.\n\n", "", id="none"
        ),
    ],
)
def test_claude_md_keeps_all_but_the_section(
    tree: Tree, held: str, before: str, after: str
) -> None:
    """The section is the master's, in its place; the rest is the held file's."""
    tree.plant("CLAUDE.md", held)
    tree.adopt(EMPTY)
    _, heading, body = scaffold("CLAUDE.md").partition(SECTION)
    assert tree.read("CLAUDE.md") == before + heading + body + after
    assert tree.run("lint")[0] == 0


# The settings (#3598).
@pytest.mark.parametrize("canons", [False, True], ids=["repository", "canon"])
def test_the_settings_are_written_and_held(tree: Tree, *, canons: bool) -> None:
    """The master's, in the canon's own tree too: one changed or missing is red."""
    if canons:
        tree.plant(identity.DECLARATION, "")
    tree.adopt(EMPTY)
    master = scaffold(canon_files.SETTINGS)
    assert tree.read(canon_files.SETTINGS) == master
    assert tree.run("lint")[0] == 0
    changed = master.replace("locked = true\n", "locked = false\n")
    tree.plant(canon_files.SETTINGS, changed)
    status, out, err = tree.run("lint")
    assert (status, out) == (1, "")
    assert err.splitlines()[0] == (
        f"{LINT}: {canon_files.SETTINGS}: is not the canon's rendering of it:"
        " run mise run fix:canon-files"
    )
    assert err.splitlines()[-2:] == ["  -locked = false", "  +locked = true"]
    tree.git("rm", "-qf", canon_files.SETTINGS)
    assert tree.run("lint") == (
        1,
        "",
        (
            f"{LINT}: {canon_files.SETTINGS}: not tracked\n"
            "  run mise run fix:canon-files, then git add it\n"
        ),
    )
    assert tree.run("fix")[0] == 0
    assert tree.read(canon_files.SETTINGS) == master


@pytest.mark.parametrize("canons", [False, True], ids=["repository", "canon"])
@pytest.mark.parametrize(
    ("config", "text", "named"),
    [
        ("mise.toml", "[settings]\nlocked = false\n", "locked"),
        ("mise.rust.toml", "[settings]\nlocked = true\n", "locked"),
        (".config/mise/config.toml", "settings.pin = false\n", "pin"),
        (
            ".config/mise/conf.d/own.toml",
            "[settings]\npin = true\njobs = 2\ncargo.binstall = true\n",
            "cargo.binstall, pin",
        ),
        ("mise.toml", "[settings]\njobs = 2\n", ""),
        ("mise.toml", '[settings.cargo]\nregistry_name = "own"\n', ""),
        ("mise.toml", "[tools]\nlocked = false\n", ""),
        ("sub/mise.toml", "[settings]\nlocked = false\n", ""),
    ],
)
def test_a_setting_the_canon_sets_is_refused_in_another_config(
    tree: Tree, config: str, text: str, named: str, *, canons: bool
) -> None:
    """Red by file and key in any config at the root; any other key is its own."""
    if canons:
        tree.plant(identity.DECLARATION, "")
    # Below the marker of a config the canon writes a part of.
    tree.plant(config, f"{canon_files.MARKER}\n{text}")
    tree.adopt(EMPTY)
    status, _, err = tree.run("lint")
    said = (
        f"{LINT}: {config}: [settings] sets {named}, which the canon decides\n"
        "  mise takes this file's value over that of .config/mise/conf.d/canon.toml:\n"
        "  run mise run fix:canon-files, then delete it here\n"
    )
    assert (status, err) == ((1, said) if named else (0, ""))


def test_a_config_git_does_not_track_sets_nothing(tree: Tree) -> None:
    """One of the machine's own, and a tracked one gone from disk."""
    tree.plant(".config/mise.toml", "[settings]\nlocked = false\n")
    tree.adopt(EMPTY)
    (tree.root / ".config/mise.toml").unlink()
    (tree.root / "mise.local.toml").write_text("[settings]\nlocked = false\n")
    assert tree.run("lint")[0] == 0


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("settings = 1\n", "settings is not an object"),
        ("settings = \n", "Invalid value (at line 1, column 12)"),
    ],
)
def test_a_config_whose_settings_cannot_be_read_is_refused(
    tree: Tree, text: str, said: str
) -> None:
    """By its file."""
    tree.adopt(EMPTY)
    tree.plant(".config/mise.toml", text)
    assert tree.run("lint") == (1, "", f"{LINT}: .config/mise.toml: {said}\n")


# The security statement.
STATEMENT = "SECURITY-INSIGHTS.yml"
EDTF = "tests/testdata/security-insights/edtf-2026-12-28.yml"
RELEASES = f'{EMPTY}[workflows."release.yml"]\n'


def reuse(*licences: str, name: str = "thing") -> str:
    """Write a REUSE.toml, an annotation for each licence.

    Returns:
        Its text.

    """
    held = "".join(
        f'[[annotations]]\npath = "**"\nSPDX-License-Identifier = "{each}"\n'
        for each in licences
    )
    return f'SPDX-PackageDownloadLocation = "https://github.com/org/{name}"\n{held}'


def vet(path: Path) -> tuple[int, str]:
    """Hold a security statement to the schema the canon vendors.

    Returns:
        cue's status and what it said.

    """
    schema = ROOT / "security/security-insights.cue"
    done = subprocess.run(
        ["cue", "vet", "-c", "-d", "#SecurityInsights", schema, path],
        capture_output=True,
        text=True,
    )
    return done.returncode, done.stderr


@pytest.mark.parametrize("values", [RELEASES, EMPTY], ids=["versioned", "continuous"])
def test_the_security_statement_conforms_to_its_schema(tree: Tree, values: str) -> None:
    """Each rendering passes; edtf's own of 2026-12-28 fails, by its keys."""
    tree.plant("REUSE.toml", reuse("MIT OR Apache-2.0"))
    tree.adopt(values)
    assert vet(tree.root / STATEMENT) == (0, "")
    status, said = vet(Path(__file__).parents[2] / EDTF)
    assert status == 1
    refused = [line for line in said.splitlines() if line.endswith("not allowed:")]
    assert refused[:2] == [
        'project."vulnerability-reporting"."security-policy": field not allowed:',
        "release: field not allowed:",
    ]


def test_the_security_statement_names_the_repository(tree: Tree) -> None:
    """The name and the licence are the tree's own, and no hole is left."""
    tree.plant("REUSE.toml", reuse("0BSD", "0BSD", name="a.thing"))
    tree.adopt(RELEASES)
    text = tree.read(STATEMENT)
    assert text == scaffold(STATEMENT).replace("<repo>", "a.thing").replace(
        "<SPDX expression>", "0BSD"
    )
    assert "<" not in text
    assert tree.run("lint") == (
        0,
        f"{LINT}: 12 file(s) are the canon's rendering\n",
        "",
    )
    (tree.root / STATEMENT).unlink()
    assert tree.run("lint")[0] == 1


def test_a_repository_with_no_release_drops_that_block_alone(tree: Tree) -> None:
    """All but `repository.release` is the versioned one's, to the last key."""
    tree.plant("REUSE.toml", reuse("0BSD"))
    tree.adopt(EMPTY)
    continuous = workflow_yaml.document(STATEMENT)
    assert tree.read(STATEMENT).endswith("primary: true\n...\n")
    tree.adopt(RELEASES)
    versioned = workflow_yaml.document(STATEMENT)
    repository = versioned["repository"]
    assert isinstance(repository, dict)
    assert repository.pop("release")["automated-pipeline"] is True
    assert continuous == versioned


@pytest.mark.parametrize("licences", [(), ("<SPDX expression>",)])
def test_no_declared_licence_is_no_security_statement(
    tree: Tree, licences: tuple[str, ...]
) -> None:
    """None named, or the scaffold's hole: no file, and lint asks for none."""
    tree.plant("REUSE.toml", reuse(*licences))
    tree.adopt(EMPTY)
    assert not (tree.root / STATEMENT).exists()
    assert tree.run("lint")[0] == 0


def test_an_untracked_reuse_toml_declares_nothing(tree: Tree) -> None:
    """A stray REUSE.toml is not the repository's."""
    (tree.root / "REUSE.toml").write_text(reuse("0BSD"))
    tree.plant(VALUES, EMPTY)
    assert tree.run("fix")[0] == 0
    assert not (tree.root / STATEMENT).exists()


@pytest.mark.parametrize(
    ("held", "why"),
    [
        pytest.param(
            reuse("MIT", "0BSD"),
            (
                "REUSE.toml names several licence expressions:\n"
                f"  0BSD\n  MIT\n  {project_licence.DECLARE}\n"
            ),
            id="licence",
        ),
        pytest.param(
            '[[annotations]]\nSPDX-License-Identifier = "0BSD"\n',
            "REUSE.toml carries no SPDX-PackageDownloadLocation\n",
            id="name",
        ),
    ],
)
def test_an_undecided_statement_is_left_and_the_others_written(
    tree: Tree, held: str, why: str
) -> None:
    """Fix says which file it left and why, and lint is red on that one alone."""
    tree.plant("REUSE.toml", held)
    tree.plant(VALUES, EMPTY)
    said = f"{STATEMENT}: cannot be rendered: {why}"
    wrote = "".join(f"{FIX}: wrote {name}\n" for name in OTHERS)
    last = f"{FIX}: 10 file(s) are the canon's rendering\n"
    assert tree.run("fix") == (0, f"{wrote}{FIX}: {said}{last}", "")
    assert not (tree.root / STATEMENT).exists()
    tree.git("add", "-A")
    assert tree.run("lint") == (1, "", f"{LINT}: {said}")


# What lint says.
def test_a_stale_comment_in_a_stub_is_red_and_the_fixer_rewrites_it(
    tree: Tree,
) -> None:
    """Edtf's gate stub of 2026-12-28: red by its opening lines, then written."""
    tree.adopt(GATE)
    path = ".github/workflows/ci.yml"
    rendered = tree.read(path)
    held = f"{STALE}---\n{rendered[rendered.index('name: gate') :]}"
    tree.plant(path, held)
    status, out, err = tree.run("lint")
    assert (status, out) == (1, "")
    assert err.splitlines()[:8] == [
        (
            f"{LINT}: {path}: is not the canon's rendering of it: run mise run"
            " fix:canon-files"
        ),
        "  --- held",
        "  +++ rendered",
        "  @@ -1,4 +0,0 @@",
        *(f"  -{line}" for line in STALE.splitlines()),
    ]
    assert tree.run("fix") == (
        0,
        f"{FIX}: wrote {path}\n{FIX}: 11 file(s) are the canon's rendering\n",
        "",
    )
    assert tree.read(path) == rendered
    assert tree.run("lint")[0] == 0


def test_a_missing_file_is_red(tree: Tree) -> None:
    """Untracked, whether or not it is on disk, and tracked but gone from it."""
    tree.adopt(GATE)
    tree.git("rm", "-q", "--cached", ".github/workflows/ci.yml")
    (tree.root / "lefthook.yml").unlink()
    assert tree.run("lint") == (
        1,
        "",
        (
            f"{LINT}: lefthook.yml: tracked, and gone from disk: run mise run"
            " fix:canon-files\n"
            f"{LINT}: .github/workflows/ci.yml: not tracked\n"
            "  run mise run fix:canon-files, then git add it\n"
        ),
    )


@pytest.mark.parametrize(
    ("name", "text", "copied"),
    [
        pytest.param(
            "records.yml",
            "jobs:\n  a:\n    steps:\n      - run: echo ok\n",
            "records.yml",
            id="a master's name",
        ),
        pytest.param(
            "weekly.yml",
            of(f"{CANON}/.github/workflows/repo-records.yml"),
            "records.yml",
            id="what a master calls",
        ),
        pytest.param(
            "weekly.yml",
            of(f"{CANON}/.github/workflows/repo-records.yml@a-branch"),
            "records.yml",
            id="at a ref holding an @",
        ),
    ],
)
def test_a_workflow_with_no_table_is_red(
    tree: Tree, name: str, text: str, copied: str
) -> None:
    """A master's by its name or by what it calls: red, naming the table."""
    tree.adopt(EMPTY)
    tree.plant(f".github/workflows/{name}", text)
    assert tree.run("lint") == (
        1,
        "",
        (
            f"{LINT}: .github/workflows/{name}: is the canon's {copied}, and"
            " .github/canon.toml has no table for it\n"
            f'  add [workflows."{copied}"], holding the inputs it passes,\n'
            "  and run mise run fix:canon-files\n"
        ),
    )


def test_a_workflow_of_another_shape_is_refused_by_its_file(tree: Tree) -> None:
    """The refusal says which file it cannot read as a workflow (#3655)."""
    tree.adopt(EMPTY)
    tree.plant(".github/workflows/own.yml", "jobs:\n  a: 1\n")
    said = f"{LINT}: .github/workflows/own.yml: jobs.a is not an object\n"
    assert tree.run("lint") == (1, "", said)


def test_a_second_copy_is_red(tree: Tree) -> None:
    """The gate stub under its old name, listed after one of the repository's."""
    tree.plant(".github/workflows/a.yml", of("$/.github/workflows/build.yml"))
    tree.plant(".github/workflows/gate.yml", of(f"{CANON}/.github/workflows/ci.yml"))
    tree.adopt(GATE)
    assert tree.run("lint") == (
        1,
        "",
        (
            f"{LINT}: .github/workflows/gate.yml: is a second copy of the canon's"
            " ci.yml: delete it\n"
        ),
    )


@pytest.mark.parametrize(
    "text",
    [
        of(f"{CANON}/.github/workflows/repro-check.yml"),
        of("other/repo/.github/workflows/repo-records.yml"),
        f"jobs:\n  a:\n    steps:\n      - uses: {CANON}/.github/actions/canon@{PIN}\n",
        "jobs:\n  a:\n    steps:\n      - run: echo ok\n",
    ],
)
def test_a_workflow_with_no_master_is_left_alone(tree: Tree, text: str) -> None:
    """The repository's own, whatever of the canon's it uses: lint is silent."""
    tree.plant(".github/workflows/own.yml", text)
    tree.adopt(EMPTY)
    assert tree.read(".github/workflows/own.yml") == text
    assert tree.run("lint") == (
        0,
        f"{LINT}: 10 file(s) are the canon's rendering\n",
        "",
    )


# The values file, refused by name.
def test_no_values_file_is_refused(tree: Tree) -> None:
    """Absent, on disk but untracked, and tracked but gone from disk."""
    want = (
        "not tracked: the canon's files are written from it\n"
        f"  copy scaffold/{VALUES} from {CANON} and git add it\n"
    )
    assert tree.refused() == want
    tree.plant(VALUES, EMPTY)
    tree.git("rm", "-q", "--cached", VALUES)
    assert tree.refused() == want
    tree.git("add", VALUES)
    (tree.root / VALUES).unlink()
    assert tree.refused() == want


@pytest.mark.parametrize(
    ("values", "said"),
    [
        ("branch = \n", "Invalid value (at line 1, column 10)"),
        ("[workflows]\n", "default-branch is not a string"),
        ('default-branch = "main"\n', "workflows is not an object"),
        (
            f"x = 1\ny = 2\n{EMPTY}",
            "x is no key of it: it holds default-branch, agreement and workflows",
        ),
        (f"agreement = true\n{EMPTY}", "agreement is not a string"),
        (f'agreement = "\\u0000"\n{EMPTY}', "agreement is not a path"),
        (
            f'{EMPTY}"ci.yml" = "main"\n',
            'workflows."ci.yml" is not an object',
        ),
        (
            f'{EMPTY}[workflows."level.yml"]\ntracks = 1.5\n',
            (
                'workflows."level.yml".tracks is not a string, a whole number or a'
                " boolean"
            ),
        ),
        *(
            (
                f'{EMPTY}[workflows."level.yml"]\ntracks = {number}\n',
                (
                    'workflows."level.yml".tracks is past 9007199254740991, the last'
                    " whole number GitHub passes exactly; write it as a string"
                ),
            )
            for number in (2**53, -(2**53))
        ),
        (
            f'{EMPTY}[workflows."scorecard.yml"]\nx = 1\n',
            'workflows."scorecard.yml".x is no input of the workflow, which takes none',
        ),
        (
            f"{GATE}x = 1\n",
            'workflows."ci.yml".x is no input of the workflow, which takes none',
        ),
        (
            f'{EMPTY}[workflows."level.yml"]\ntracks = "source"\ntrack = "build"\n',
            (
                'workflows."level.yml".track is no input of the workflow, which takes'
                " tracks"
            ),
        ),
        (
            f'{EMPTY}[workflows."continuous.yml"]\nclasses = "oci-image"\n',
            (
                'workflows."continuous.yml".classes is no input of the workflow, which'
                " takes dockerfile, context, smoke-test, prepare, binary-crate,"
                " image-title, image-description"
            ),
        ),
        (
            f'{EMPTY}[workflows."publish.yml"]\nmint-doi = true\n',
            'workflows."publish.yml" lacks classes, which the workflow requires',
        ),
    ],
)
def test_a_values_file_is_refused_by_name(tree: Tree, values: str, said: str) -> None:
    """Each refusal's words, the file its subject, and nothing written."""
    tree.plant(VALUES, values)
    assert tree.refused() == f"{said}\n"


def test_a_table_with_no_master_is_refused(tree: Tree) -> None:
    """The name, and the names there are."""
    tree.plant(VALUES, f'{EMPTY}[workflows."gate.yml"]\n')
    names = ", ".join(MASTERS)
    assert tree.refused() == (
        f'workflows."gate.yml" names no workflow of the canon\'s: {names}\n'
    )


def test_a_file_that_is_not_text_is_refused(tree: Tree) -> None:
    """A held file the rendering keeps part of, not UTF-8: its own refusal."""
    tree.plant(VALUES, EMPTY)
    (tree.root / ".editorconfig").write_bytes(b"x\n\xff\n")
    assert tree.run("fix") == (
        1,
        "",
        f"{FIX}: .editorconfig: not UTF-8: byte 2 cannot be decoded\n",
    )


# The command.
def test_the_fixer_writes_what_the_canon_takes_alone_in_its_own_tree(
    tree: Tree,
) -> None:
    """The tree that tracks the identity holds the other files' masters."""
    tree.plant(identity.DECLARATION, "")
    assert tree.run("fix") == (
        0,
        (
            f"{FIX}: wrote {canon_files.ATTRIBUTION}\n"
            f"{FIX}: wrote {canon_files.SETTINGS}\n"
            f"{FIX}: wrote .miserc.toml\n"
            f"{FIX}: wrote mise.linux.toml\n"
            f"{FIX}: 4 file(s) are the canon's rendering\n"
        ),
        "",
    )
    for name in canon_files.CANONS:
        assert tree.read(name) == scaffold(name)
    assert not Path("lefthook.yml").exists()


@pytest.mark.parametrize(
    "name", [canon_files.ATTRIBUTION, ".miserc.toml", "mise.linux.toml"]
)
def test_what_the_canon_takes_is_held_to_its_master(tree: Tree, name: str) -> None:
    """One that differs is red by its file, and the fixer writes it back."""
    as_canon(tree)
    tree.plant(name, scaffold(name) + "x = 1\n")
    status, out, err = tree.run("lint")
    assert (status, out) == (1, "")
    first, *_, last = err.splitlines()
    assert first == (
        f"{LINT}: {name}: is not the canon's rendering of it: run mise run"
        " fix:canon-files"
    )
    assert last == "  -x = 1"
    assert tree.run("fix")[0] == 0
    assert tree.read(name) == scaffold(name)


# The masters, held in the canon's own tree (#3579).
def green(masters: int) -> str:
    """Say what lint does of the canon's own tree, with this many masters.

    Returns:
        Its two lines.

    """
    return (
        f"{LINT}: 4 file(s) are the canon's rendering\n"
        f"{LINT}: {masters} master(s) pass what they use takes\n"
    )


def as_canon(tree: Tree) -> None:
    """Make the tree the canon's own, what it takes of its own files written."""
    tree.plant(identity.DECLARATION, "")
    for name in canon_files.CANONS:
        tree.plant(name, scaffold(name))


def test_every_master_passes_what_it_uses_takes(tree: Tree) -> None:
    """The delivered masters against the workflows and actions beside them."""
    as_canon(tree)
    assert tree.run("lint") == (0, green(len(MASTERS)), "")


SHARED = "monumental-archive/.github/.github/workflows/shared.yml"
TAKES = """\
on:
  workflow_call:
    inputs:
      must: {type: string, required: true}
      may: {type: string}
    secrets:
      key: {required: true}
      spare: {required: false}
"""


@pytest.mark.parametrize(
    ("passed", "said"),
    [
        ("with: {must: x}\n    secrets: {key: x}", []),
        ("with: {must: x, may: x}\n    secrets: {key: x, spare: x}", []),
        ("with: {must: x}\n    secrets: inherit", []),
        (
            "with: {must: x}\n    secrets: {key: x, old: x}",
            [f"passes the secret old, which {SHARED} does not declare"],
        ),
        (
            "with: {must: x}\n    secrets: {spare: x}",
            [f"lacks the secret key, which {SHARED} requires"],
        ),
        ("with: {must: x}", [f"lacks the secret key, which {SHARED} requires"]),
        (
            "with: {old: x}\n    secrets: inherit",
            [
                f"passes the input old, which {SHARED} does not declare",
                f"lacks the input must, which {SHARED} requires",
            ],
        ),
    ],
)
def test_a_master_is_held_to_the_workflow_beside_it(
    tree: Tree, monkeypatch: pytest.MonkeyPatch, passed: str, said: list[str]
) -> None:
    """One finding for each input or secret the two disagree on.

    The master beside it calls nothing, and is passed over.
    """
    as_canon(tree)
    tree.plant(".github/workflows/shared.yml", TAKES)
    tree.plant("workflow-templates/a.yml", of(SHARED) + f"    {passed}\n")
    tree.plant("workflow-templates/b.yml", "jobs:\n  b:\n    steps: []\n")
    monkeypatch.setattr(canon_files, "ROOT", tree.root)
    monkeypatch.setattr(canon_files, "TEMPLATES", tree.root / "workflow-templates")
    status, out, err = tree.run("lint")
    assert err.splitlines() == [
        f"{LINT}: workflow-templates/a.yml: {each}" for each in said
    ]
    assert (status, out) == ((1, "") if said else (0, green(2)))


ACTION = f"{CANON}/.github/actions/act"


@pytest.mark.parametrize(
    ("uses", "passed", "said"),
    [
        (f"{ACTION}@{PIN}", "{must: x}", []),
        (f"{ACTION}@{PIN}", "{must: x, may: x}", []),
        (
            f"{ACTION}@{PIN}",
            "{must: x, old: x}",
            [f"passes the input old, which {ACTION} does not declare"],
        ),
        (
            f"{ACTION}@{PIN}",
            "{may: x}",
            [f"lacks the input must, which {ACTION} requires"],
        ),
        (ACTION, "{may: x}", [f"lacks the input must, which {ACTION} requires"]),
        (f"actions/checkout@{PIN}", "{old: x}", []),
    ],
)
def test_a_masters_step_is_held_to_the_canon_action_beside_it(
    tree: Tree, monkeypatch: pytest.MonkeyPatch, uses: str, passed: str, said: list[str]
) -> None:
    """A finding for each input the two disagree on, at the step after a script.

    A step that names no pin is held too, its pin being lint:template-pins'
    to ask for. Another repository's action is passed over: the gate asks no
    network.
    """
    as_canon(tree)
    tree.plant(
        ".github/actions/act/action.yml",
        "inputs:\n  must: {required: true}\n  may: {required: false}\n",
    )
    tree.plant(
        "workflow-templates/a.yml",
        "jobs:\n  a:\n    steps:\n      - run: echo ok\n"
        f"      - uses: {uses}\n        with: {passed}\n",
    )
    monkeypatch.setattr(canon_files, "ROOT", tree.root)
    monkeypatch.setattr(canon_files, "TEMPLATES", tree.root / "workflow-templates")
    status, out, err = tree.run("lint")
    assert err.splitlines() == [
        f"{LINT}: workflow-templates/a.yml: {each}" for each in said
    ]
    assert (status, out) == ((1, "") if said else (0, green(1)))


def test_a_half_that_is_neither_is_a_usage_error(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Argparse's exit 2, naming the two."""
    with pytest.raises(SystemExit) as ended:
        canon_files.main(["write"])
    assert ended.value.code == support.USAGE
    out, err = capfd.readouterr()
    assert not out
    assert err.splitlines()[-1].startswith(
        "belt canon-files: error: argument half: invalid choice: 'write'"
    )
