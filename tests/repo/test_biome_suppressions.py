"""The belt's real `lint:biome` on a biome ignore (#2137, #2706, #3610).

Each row plants a scaffolded tree and runs the task through mise: the
`-all` and `-start`/`-end` plants are red by file, line and remedy, and
so is the form inside a string (#3863); a one-line ignore that suppresses
a finding is clean. Before the helper, `lint:biome` was green on every
red plant. The helper's own
rows are tests/unit/test_biome_suppressions.py's.

Two rows hold which ignores the task judges (#3610), nothing being
installed in any tree here, as in the gate. With a package.json tracked, an
import of a package and an ignore for a rule that reads packages are left to
`lint:biome-types`; with none tracked, no other run follows, and an ignore
that suppresses nothing is red.
"""

import re
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from belt import biome_suppressions as bsup
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from tests.support import shared as support

# The task that runs the helper.
TASK = "lint:biome"
SCAFFOLD = repo_support.CANON / "scaffold"
# biome colours its report whatever NO_COLOR says; the rows read words.
STYLE = re.compile(r"\x1b\[[0-9;]*m")


PACKAGE = (
    '{\n  "name": "fixture",\n  "private": true,\n  "type": "module",\n'
    '  "engines": {\n    "node": ">=24"\n  }\n}\n'
)
ALL = (
    "/** biome-ignore-all lint/suspicious/noDebugger: planted */\n"
    "export const PLANT_ALL: number = 0;\n"
)
RANGE = (
    "// biome-ignore-start lint/suspicious/noConsole: planted\n"
    "export const PLANT_RANGE: number = 1;\n"
    "// biome-ignore-end lint/suspicious/noConsole: planted\n"
)
ONE_LINE = (
    "export function plantLine(): void {\n"
    "  // biome-ignore lint/suspicious/noDebugger: planted\n"
    "  debugger;\n"
    "}\n"
)
IN_STRING = (
    'export const PLANT_STRING: string = "// biome-ignore-all lint/x/y: planted";\n'
)
# A package the tree declares and nothing installed, and an ignore for a rule
# of biome's `types` domain.
DEPENDENT = PACKAGE.replace(
    '  "engines"', '  "dependencies": {\n    "pkg": "1.0.0"\n  },\n  "engines"'
)
IMPORT = (
    'import { later } from "pkg";\n\n'
    "export function start(): void {\n"
    "  // biome-ignore lint/nursery/noFloatingPromises: planted\n"
    "  later();\n"
    "}\n"
)
STALE = (
    "// biome-ignore lint/suspicious/noDebugger: planted\n"
    "export const PLANT_STALE: number = 2;\n"
)


def lint_biome(
    base: Path, source: str, *, env: support.Env, package: str = PACKAGE
) -> subprocess.CompletedProcess[str]:
    """Plant `source` as `src/plant.ts` in a scaffolded tree; run the task.

    `package` is the text of the tree's package.json, and the tree has none
    where it is empty.

    Returns:
        The finished `mise run lint:biome`, its output uncoloured.

    """
    tree = base / "tree"
    (tree / "src").mkdir(parents=True)
    (tree / "mise.toml").write_text(repo_support.delivered())
    (tree / "biome.json").write_text((SCAFFOLD / "biome.json.stub").read_text())
    if package:
        (tree / "package.json").write_text(package)
    (tree / "src" / "plant.ts").write_text(source)
    environ = env()
    for argv in (["git", "init", "-q"], ["git", "add", "-A"]):
        subprocess.run(argv, cwd=tree, env=environ, check=True)
    scratch = base / "tmp"
    scratch.mkdir()
    done = subprocess.run(
        ["mise", "run", TASK],
        cwd=tree,
        env=repo_support.mise_env(
            base,
            env=env,
            NO_COLOR="1",
            TMPDIR=str(scratch),
        ),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=600,
    )
    done.stdout = STYLE.sub("", done.stdout)
    done.stderr = STYLE.sub("", done.stderr)
    return done


# The belt's real task: the before/after rows of #2137.
def assert_red(source: str, *where: str, env: support.Env) -> None:
    """Assert the plant reds the task by file:line and remedy."""
    with tempfile.TemporaryDirectory() as tmp:
        done = lint_biome(Path(tmp), source, env=env)
    out = done.stdout + done.stderr
    assert done.returncode == 1, out
    assert bsup.HEAD in out
    for line in where:
        assert f"  {line}\n" in out
    for line in bsup.REMEDY:
        assert f"  {line}\n" in out
    assert "lint:biome: clean across" not in out


def assert_clean(source: str, *, env: support.Env) -> None:
    """Assert the plant leaves the task green."""
    with tempfile.TemporaryDirectory() as tmp:
        done = lint_biome(Path(tmp), source, env=env)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert "lint:biome: clean across" in out


def test_a_file_wide_ignore_is_red(env: support.Env) -> None:
    """`biome-ignore-all`, which biome never reports unused."""
    assert_red(ALL, "src/plant.ts:1: biome-ignore-all", env=env)


def test_a_range_ignore_is_red(env: support.Env) -> None:
    """`biome-ignore-start` and `-end`, both named."""
    assert_red(
        RANGE,
        "src/plant.ts:1: biome-ignore-start",
        "src/plant.ts:3: biome-ignore-end",
        env=env,
    )


def test_a_one_line_ignore_is_clean(env: support.Env) -> None:
    """The form that expires, suppressing the finding it names."""
    assert_clean(ONE_LINE, env=env)


def test_the_form_in_a_string_is_red(env: support.Env) -> None:
    """A line is refused by its words, a comment or not (#3863)."""
    assert_red(IN_STRING, "src/plant.ts:1: biome-ignore-all", env=env)


def test_a_package_import_is_not_judged_before_the_install(env: support.Env) -> None:
    """Nor is the ignore of a rule that reads the package (#3610)."""
    with tempfile.TemporaryDirectory() as tmp:
        done = lint_biome(Path(tmp), IMPORT, env=env, package=DEPENDENT)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert "lint:biome: clean across" in out


def test_a_stale_ignore_is_red_where_no_package_json_is_tracked(
    env: support.Env,
) -> None:
    """No `lint:biome-types` follows there, so this run judges it (#3610)."""
    with tempfile.TemporaryDirectory() as tmp:
        done = lint_biome(Path(tmp), STALE, env=env, package="")
    out = done.stdout + done.stderr
    assert done.returncode == 1, out
    assert "suppressions/unused" in out
    assert "src/plant.ts:1:1" in out
