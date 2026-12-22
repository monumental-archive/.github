"""The readers of a task's guard, on planted bodies and commands (#1410, #2706).

tests/repo/guards.py reads what a belt task tests before it may skip,
for the laws of tests/repo/test_audit_legs.py and
tests/repo/test_gate_shard.py, which hold it to the real tasks. These
rows hold each shape it reads: a command's guard in its syntax tree, a
selection in shell, a delivered function, and the scripts and modules
a helper brings.
"""

from typing import TYPE_CHECKING

import pytest

from belt import selections
from tests.repo import guards
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


# A task file of one command (#2706), and planted commands for it.
LAUNCH = '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}"'
GUARDED = """import subprocess
from belt import selections
from belt.skipped import skipped


def main(argv: list[str]) -> int:
    files = selections.selected("dockerfiles")
    if not files:
        return skipped("no Dockerfile tracked")
    return subprocess.run(["hadolint", *files]).returncode
"""


def planted(
    tmp_path: Path, command: str, module: str
) -> tuple[guards.Tree, guards.Task]:
    """Plant a command's module beside the canon's belt, and its task file.

    Returns:
        The tree, its package the planted one, and the task.

    """
    package = tmp_path / "belt"
    package.mkdir()
    (package / f"{command.replace('-', '_')}.py").write_text(module)
    text = f"#!/usr/bin/env bash\nset -euo pipefail\n{LAUNCH} {command}\n"
    return guards.Tree(repo_support.MISE, package), {"run": text}


def test_a_commands_guard_is_read_from_its_python(tmp_path: Path) -> None:
    """A task of one command skips in it: its pathspecs and its line (#2706)."""
    tree, task = planted(tmp_path, "lint-planted", GUARDED)
    text = guards.body(tree, task)
    lines = guards.expand(tree, text, set())
    dockerfiles = set(selections.SELECTIONS["dockerfiles"])
    assert guards.guard(tree, text, lines) == guards.Guarded(dockerfiles, 2)


def test_a_body_of_two_commands_is_read_by_its_shell(tmp_path: Path) -> None:
    """A command's skip ends the command, never the line after it."""
    tree, task = planted(tmp_path, "lint-planted", GUARDED)
    text = f"{guards.body(tree, task)}hadolint --version\n"
    assert guards.guard(tree, text, guards.expand(tree, text, set())) == guards.Guarded(
        set(), None
    )


# What a holder module and a never-returning helper say, for the rows
# that follow a call into another belt module (#2706).
HOLDER = """from belt import tracked
from belt.skipped import skipped


def audited(leg, manifest, measure):
    if not tracked.has(manifest):
        return skipped(f"no {manifest}")
    return measure()
"""


NEVER = """from typing import Never


def unknown(name: str, why: str) -> Never:
    raise SystemExit(why)
"""


STARTER = """import subprocess


def version() -> str:
    return subprocess.run(["yq", "--version"], check=True).stdout
"""


MODULES = {
    "belt.coverage_floor": HOLDER,
    "belt.fuzz_search": NEVER,
    "belt.yq_version": STARTER,
}

SKIPS = '        return skipped("none")\n'

FUZZ = (
    "        named = os.environ.get('FUZZ_TARGET')\n"
    "        if not named:\n"
    '            return skipped("no fuzz/")\n'
    "        fuzz_search.unknown(named, 'not here')\n"
)


@pytest.mark.parametrize(
    ("source", "paths", "started"),
    [
        pytest.param(
            'X = ("a.yml", "*.yaml")\ndef main(argv):\n'
            "    if not tracked.tracked(selections.VENDOR, *X):\n" + SKIPS,
            {"a.yml", "*.yaml"},
            set(),
            id="a constant, starred, its exclusion left out",
        ),
        pytest.param(
            "def main(argv):\n    if not identity.is_canon():\n" + SKIPS,
            {"security/identity.toml"},
            set(),
            id="the canon's own declaration",
        ),
        pytest.param(
            "def main(argv):\n    if not tracked.tracked():\n" + SKIPS,
            {"*"},
            set(),
            id="every file",
        ),
        pytest.param(
            "def main(argv):\n    if not tracked.has(argv[0]):\n" + SKIPS,
            {"*"},
            set(),
            id="a pathspec computed at run time",
        ),
        pytest.param(
            "def main(argv):\n    if not selections.selected(argv[0]):\n" + SKIPS,
            {"*"},
            set(),
            id="a selection computed at run time",
        ),
        pytest.param(
            "def main(argv):\n    if not is_repository():\n" + SKIPS,
            set(),
            set(),
            id="a guard that reads no tracked file",
        ),
        pytest.param(
            "def main(argv):\n"
            "    argparse.ArgumentParser(description=__doc__.splitlines()[0])"
            ".parse_args(argv)\n"
            '    if not tracked.has("release.yml"):\n' + SKIPS,
            {"release.yml"},
            set(),
            id="slice 6: a description from __doc__",
        ),
        pytest.param(
            "def main(argv):\n"
            "    args = parser.parse_args(argv, namespace=Args())\n"
            "    os.environ.setdefault('X', '1')\n"
            "    print(findings.task_name())\n"
            '    if not tracked.has("release.yml"):\n' + SKIPS,
            {"release.yml"},
            set(),
            id="slice 10: a namespace, the environment, the task's name",
        ),
        pytest.param(
            "def main(argv):\n"
            "    args, rest = parser.parse_known_args(argv)\n"
            '    workflows = selections.selected("workflows")\n'
            "    if not workflows:\n" + SKIPS,
            {".github/workflows/*.y*ml"},
            set(),
            id="slice 2: parse_known_args, then a selection",
        ),
        pytest.param(
            'TASK_SHELL = ("*mise-tasks/*", "*mise/tasks/*")\n'
            "def selected(mode):\n"
            '    if mode == "tasks":\n'
            "        return tracked.tracked(*TASK_SHELL)\n"
            '    if mode == "all":\n'
            '        return selections.selected("actions")'
            ' + selections.selected("templates")\n'
            '    return selections.selected("actions")\n'
            "def main(argv):\n"
            "    files = selected(argv[0])\n"
            "    if not files:\n"
            "        if fix:\n"
            '            print("fixed nothing")\n'
            "            return 0\n" + SKIPS,
            {
                "*mise-tasks/*",
                "*mise/tasks/*",
                *selections.SELECTIONS["actions"],
                *selections.SELECTIONS["templates"],
            },
            set(),
            id="slice 2: a same-module helper choosing by mode, a fixer's branch",
        ),
        pytest.param(
            'def main(argv):\n    if not Path(".coverage-floor").is_file():\n' + SKIPS,
            {".coverage-floor"},
            set(),
            id="slice 8: a literal path's existence",
        ),
        pytest.param(
            "from belt import coverage_floor\n"
            "def main(argv):\n"
            '    return coverage_floor.audited(LEG, "Cargo.toml", measure)\n',
            {"Cargo.toml"},
            set(),
            id="slice 8: a guard in a belt module, its pathspec handed in",
        ),
        pytest.param(
            "from belt import fuzz_search\n"
            "def main(argv):\n"
            '    if not tracked.has("fuzz/Cargo.toml"):\n' + FUZZ,
            {"fuzz/Cargo.toml"},
            set(),
            id="slice 9: rust fuzz, a skip or a Never call",
        ),
        pytest.param(
            "from belt import fuzz_search\n"
            "def main(argv):\n"
            '    modules = selections.selected("go-modules")\n'
            "    if not modules:\n" + FUZZ,
            {"go.mod", "*/go.mod"},
            set(),
            id="slice 9: go fuzz, the same shape on a selection",
        ),
        pytest.param(
            "def main(argv):\n"
            '    files = [f for f in tracked.tracked("*.py") if is_property(f)]\n'
            "    if not files:\n" + SKIPS,
            {"*.py"},
            set(),
            id="slice 10: a filter over the tracked files",
        ),
        pytest.param(
            "def run(args):\n"
            '    if not tracked.has("Cargo.toml"):\n' + SKIPS + "    return 0\n"
            "def main(argv):\n    return run(argv)\n",
            {"Cargo.toml"},
            set(),
            id="slice 10: the guard in a helper main calls",
        ),
        pytest.param(
            "def main(argv):\n"
            '    locks = tracked.tracked("Cargo.lock", "*/Cargo.lock")\n'
            '    if not any("pgrx" in Path(f).read_text() for f in locks):\n' + SKIPS,
            {"Cargo.lock", "*/Cargo.lock"},
            set(),
            id="slice 10: a guard on a lockfile's content",
        ),
        pytest.param(
            "import subprocess\n"
            "def main(argv):\n"
            '    subprocess.run(["hadolint", "--version"])\n'
            '    if not tracked.has("Dockerfile"):\n' + SKIPS,
            {"Dockerfile"},
            {"hadolint"},
            id="a tool started before the guard",
        ),
        pytest.param(
            "from belt import yq_version\n"
            "def main(argv):\n"
            "    yq_version.version()\n"
            '    if not tracked.has("a.yml"):\n' + SKIPS,
            {"a.yml"},
            {"yq"},
            id="a tool a belt module starts before the guard",
        ),
        pytest.param(
            "def main(argv):\n    if argv:\n        print(argv)\n"
            + SKIPS.replace("        ", "    ", 1),
            None,
            None,
            id="a branch that may fall through",
        ),
        pytest.param("def main(argv):\n    return 0\n", None, None, id="no skip"),
        pytest.param("X = 1\n", None, None, id="no main"),
    ],
)
def test_a_commands_guard_is_read_by_its_shape(
    source: str, paths: set[str] | None, started: set[str] | None
) -> None:
    """Each shape `repo_support.python_guard` reads, or finds no guard in (#2706)."""
    got = repo_support.python_guard(source, MODULES.get)
    want = None if paths is None else (paths, started)
    assert (None if got is None else (set(got.paths), set(got.started))) == want


def test_a_message_is_not_a_call() -> None:
    """A tool named in a quoted message or a comment is not called."""
    lines = guards.expand(
        guards.REAL,
        '# hadolint would\necho "run hadolint first"\nbad="${bad} (hadolint)"\n'
        "hadolint=$(state hadolint)\nif [[ ${hadolint} == x ]]; then :; fi\n",
        set(),
    )
    shell = "\n".join(line for _, line in lines)
    assert guards.shell_calls(shell, ["hadolint"]) is None


def test_a_continued_selection_is_read_whole() -> None:
    """A backslash-continued `org_tracked` is one guard (#1410, lint:biome)."""
    lines = guards.expand(
        guards.REAL,
        "files=() && while IFS= read -r -d '' f; do files+=(\"${f}\"); done"
        ' < <(org_tracked ":!vendor/**" "*.js" \\\n  "*.json" "*.css")\n'
        '[[ -n ${files[0]+set} ]] || {\n  echo "x: skipped"\n  exit 0\n}\n',
        set(),
    )
    skip = guards.first_skip(lines)
    if skip is None:
        pytest.fail("the planted body never skips")
    assert {"*.js", "*.json", "*.css"} == guards.guard_paths(lines[: skip + 1])


@pytest.mark.parametrize(
    ("selections", "want"),
    [
        ("workflows", {".github/workflows/*.y*ml"}),
        ("templates", {"workflow-templates/*.y*ml"}),
        (
            "actions",
            {
                ".github/workflows/*.y*ml",
                "action.yml",
                "action.yaml",
                "*/action.yml",
                "*/action.yaml",
            },
        ),
        (
            "workflows templates",
            {".github/workflows/*.y*ml", "workflow-templates/*.y*ml"},
        ),
        ("go-modules", {"go.mod", "*/go.mod"}),
    ],
)
def test_a_selection_guards_with_its_own_pathspec(
    selections: str, want: set[str]
) -> None:
    """A body reading `belt selections` is guarded on what it selects (#2007).

    belt/selections.py names each selection; a task reading the
    workflows is guarded on the workflows alone, and one reading the
    templates on the templates alone.
    """
    skip = '[[ -n ${f[0]+set} ]] || {\n  echo "x: skipped"\n  exit 0\n}\n'
    read = f"f=() && org_nul_read f {LAUNCH} selections {selections}\n"
    lines = guards.expand(guards.REAL, read + skip, set())
    at = guards.first_skip(lines)
    if at is None:
        pytest.fail("the planted body never skips")
    assert want == guards.guard_paths(lines[: at + 1])


def test_an_uncalled_function_is_dropped_and_a_nested_one_kept() -> None:
    """A function counts when called, or called by one that is."""
    text = (
        'a() { org_tracked_read "$1" one; }\n'
        'b() {\n  a "$1"\n}\n'
        'c() { org_tracked_read "$1" three; }\n'
        "f=() && b f\n"
    )
    assert (
        guards.called_only(text)
        == 'a() { org_tracked_read "$1" one; }\nb() {\n  a "$1"\n}\nf=() && b f\n'
    )


@pytest.mark.parametrize(
    ("text", "cmd"),
    [
        ('xargs -0 hadolint "$f"', "hadolint"),
        ("cargo deny check bans", "cargo-deny"),
        ("out=$(jq -r .x f)", "jq"),
        ("FOO=1 stele verify", "stele"),
        (f"{LAUNCH} measured cargo nextest run --workspace", "cargo-nextest"),
    ],
)
def test_xargs_and_cargo_subcommands_are_calls(text: str, cmd: str) -> None:
    """`xargs -0 tool`, `cargo deny` and a `measured` command are calls."""
    assert guards.shell_calls(text, [cmd]) == 0


@pytest.mark.parametrize(
    ("text", "reaches"),
    [
        ('org_finding "" "a finding"', True),
        ("org_tracked_has deny.toml || exit 0", True),
        ('org_finding_annotated "" \\\n  "a finding"', True),
        ('org_say "no record"', False),
        ('# org_finding "" "commented out"', False),
        ("echo 'org_finding \"\" quoted'", False),
        ("declare -F org_finding > /dev/null", False),
    ],
)
def test_a_delivered_function_is_inlined_where_called(
    text: str, *, reaches: bool
) -> None:
    """A function BASH_ENV delivers runs its body at the call (#2391).

    org_finding reaches jq through org__finding_record, and
    org_tracked_has through org_finding; org_say records nothing, and a
    name in a comment, a single-quoted literal or as an argument is no
    call.
    """
    lines = guards.expand(guards.REAL, text, set())
    shell = "\n".join(line for _, line in lines)
    assert (guards.shell_calls(shell, ["jq"]) is not None) == reaches


def test_a_helper_brings_the_belt_modules_it_imports() -> None:
    """embedded_shell.py brings workflow_yaml.py, and its own first (#1846)."""
    brought = guards.belt_imports(guards.REAL, "embedded_shell.py")
    assert brought[0] == "embedded_shell.py"
    assert "workflow_yaml.py" in brought


# A planted belt's config: its BASH_ENV delivers no function, so
# `delivered` reads the planted belt and finds nothing (#2459).
PLANTED_CONFIG = '[env]\nBASH_ENV = ""\n'


def planted_belt(
    plant: repo_support.Plant, tmp_path: Path, files: Mapping[str, str]
) -> guards.Tree:
    """Plant a belt of a row's own under its `tmp_path`, by conftest's `plant`.

    Returns:
        The Tree: each file (a path from the tree's top, `x.sh` in the
        belt, `belt/x.py` in its package) beside `PLANTED_CONFIG` as
        `config.toml`.

    """
    top = plant(tmp_path, [], {"config.toml": PLANTED_CONFIG, **files})
    return guards.Tree(top, top / "belt")


def test_a_belt_script_a_helper_runs_is_inlined(
    plant: repo_support.Plant, tmp_path: Path
) -> None:
    """Planted: a helper sources a script it hands `script()`; its lines follow.

    mutants.py runs mutants-go.sh the same way (#2037). A script only
    named in a string or a docstring is not run, whether or not the
    helper spawns.
    """
    tree = planted_belt(
        plant,
        tmp_path,
        {
            "planted.sh": "f() {\n  hadolint Dockerfile\n}\n",
            "named.sh": "shfmt -d x\n",
            "belt/runs.py": (
                '"""Runs planted.sh, never named.sh."""\n'
                "import subprocess\n"
                "from pathlib import Path\n"
                "from belt.belt_scripts import script\n"
                'HERE = script(support.MISE, "planted.sh")\n'
                'NAMED = "named.sh"\n'
                'subprocess.run(["bash", "-c", f". {HERE}; f"], check=True)\n'
            ),
        },
    )
    assert guards.python_code(tree, "runs.py").scripts == ["planted.sh"]
    assert guards.expand(tree, f"{LAUNCH} runs", set()) == [
        ("sh", f"{LAUNCH} runs"),
        ("py:runs.py", "python3"),
        ("sh", "f() {"),
        ("sh", "  hadolint Dockerfile"),
        ("sh", "}"),
    ]


def test_a_script_named_in_a_message_is_not_inlined(
    plant: repo_support.Plant, tmp_path: Path
) -> None:
    """Planted: a script named only in a message (#1903)."""
    tree = planted_belt(
        plant,
        tmp_path,
        {
            "planted.sh": "hadolint Dockerfile\n",
            "belt/says.py": (
                "import subprocess\n"
                'print("run hadolint, or planted.sh, by hand")\n'
                'subprocess.run(["git", "status"], check=True)\n'
            ),
        },
    )
    assert guards.expand(tree, f"{LAUNCH} says", set()) == [
        ("sh", f"{LAUNCH} says"),
        ("py:says.py", "python3"),
    ]


def test_the_belt_helpers_that_run_no_belt_script() -> None:
    """The belt's real helpers that name no script run none.

    rust_lint.py and pg_clippy.py reach the clippy ladder and the pgrx
    provisioning in process (#2191); testing_adoption.py names the
    mutation scripts and runs none.
    """
    for helper in ("rust_lint.py", "pg_clippy.py"):
        reached: set[str] = {
            name
            for module in guards.belt_imports(guards.REAL, helper)
            for name in guards.python_code(guards.REAL, module).scripts
        }
        assert not reached
    assert guards.python_code(guards.REAL, "testing_adoption.py").scripts == []
    assert guards.expand(guards.REAL, f"{LAUNCH} testing-adoption", set()) == [
        ("sh", f"{LAUNCH} testing-adoption"),
        ("py:testing_adoption.py", "python3"),
    ]


def test_quoted_literals_are_blanked_and_a_substitution_kept() -> None:
    """Single quotes and a plain double quote empty; `"$(...)"` stays."""
    text = 'a \'b c\' "d" "$(e f)" \\\ng'
    assert guards.strip_literals(text) == 'a \'\' "" "$(e f)"  \ng'


def test_a_call_inside_a_quoted_substitution_is_a_call() -> None:
    """`"$(jq ...)"` runs jq; a comment naming it after `then` does not."""
    assert guards.shell_calls('x="$(jq -r .a f)"\n', ["jq"]) == 0
    assert guards.shell_calls("# lint, then jq\n", ["jq"]) is None
