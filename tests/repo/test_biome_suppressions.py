"""The belt's real `lint:biome` on a wide biome ignore (#2137, #2706).

Each row plants a scaffolded tree and runs the task through mise: the
`-all` and `-start`/`-end` plants are red by file, line and remedy,
and a one-line ignore that suppresses a finding, or the form inside a
string, is clean. Those rows are the before/after test: before the
helper, `lint:biome` was green on both red plants. The helper's own
rows are tests/unit/test_biome_suppressions.py's.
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
BELT = repo_support.MISE
SCAFFOLD = BELT.parent / "scaffold"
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


def lint_biome(
    base: Path, source: str, *, env: support.Env
) -> subprocess.CompletedProcess[str]:
    """Plant `source` as `src/plant.ts` in a scaffolded tree; run the task.

    Returns:
        The finished `mise run lint:biome`, its output uncoloured.

    """
    tree = base / "tree"
    (tree / "src").mkdir(parents=True)
    # Installed, for a repository that declares no dependencies.
    (tree / "node_modules").mkdir()
    for name, dest in (("mise.toml", "mise.toml"), ("biome.json.stub", "biome.json")):
        text = (SCAFFOLD / name).read_text()
        (tree / dest).write_text(text)
    (tree / "package.json").write_text(PACKAGE)
    (tree / "src" / "plant.ts").write_text(source)
    environ = env()
    for argv in (["git", "init", "-q"], ["git", "add", "-A"]):
        subprocess.run(argv, cwd=tree, env=environ, check=True)
    config = base / "config"
    config.mkdir()
    scratch = base / "tmp"
    scratch.mkdir()
    done = subprocess.run(
        ["mise", "run", TASK],
        cwd=tree,
        env=env(
            MISE_CONFIG_DIR=str(config),
            XDG_CONFIG_HOME=str(config),
            MISE_GLOBAL_CONFIG_FILE=str(BELT / "config.toml"),
            MISE_TRUSTED_CONFIG_PATHS=f"{base}:{BELT.parent}",
            MISE_OFFLINE="1",
            MISE_YES="1",
            MISE_AUTO_INSTALL="0",
            MISE_TASK_RUN_AUTO_INSTALL="0",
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


def test_the_form_in_a_string_is_clean(env: support.Env) -> None:
    """Text in a literal is not a suppression."""
    assert_clean(IN_STRING, env=env)
