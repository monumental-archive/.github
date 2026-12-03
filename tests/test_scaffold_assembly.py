"""lint:scaffold-assembly assembles every stub at its own path (#2189).

`scaffold/` holds each stub at the path it takes in a new repository,
and a trailing `.stub` is stripped on assembly; the task's `declined`
table is the one list, so a stub added to scaffold/ is assembled with
no table to edit.

The row runs the task's own file in a planted canon tree (the real
scaffold/, the probe and its files) with one new stub planted under
scaffold/, and a stub `mise` on PATH that names one fixer and one gate
task and records what the assembled repository tracks each time it is
asked to run one. The assembled repository's own gate is the real
task's business in the canon's gate, not this row's.
"""

import subprocess
from pathlib import Path

from tests import support

TASK = "lint:scaffold-assembly"
JQ = Path(support.tool("jq")).parent
# A stub mise: one fixer and one gate task; each run records the
# assembled tree's tracked files.
MISE = """\
#!/usr/bin/env bash
case "$1 $2" in
  "tasks ls") printf '[{"name":"fix:probe"},{"name":"lint:probe"}]\\n' ;;
  "run "*) git ls-files >> "${STUB_LOG}" ;;
  *) exit 2 ;;
esac
"""
NEW = "docs/new-guide.md.stub"


def test_a_new_stub_is_assembled_with_no_table_change(
    tmp_path: Path,
    canon: support.Canon,
    track: support.Track,
    env: support.Env,
    task_run: support.TaskRunner,
) -> None:
    """A stub planted under scaffold/ lands at its path, `.stub` stripped."""
    tree = canon(
        tmp_path / "canon",
        "scaffold/",
        "LICENSE",
        "workflow-templates/ci.yml",
        stubs={f"scaffold/{NEW}": "# A guide a new repository copies.\n"},
    )
    track(tree)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "mise").write_text(MISE, encoding="utf-8")
    (bindir / "mise").chmod(0o755)
    log = tmp_path / "tracked.log"
    environ = env(
        ORG_BELT_DIR=str(tree / "mise"),
        STUB_LOG=str(log),
    )
    environ["PATH"] = f"{bindir}:{JQ}:{environ['PATH']}"
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=tree,
        env=environ | as_mise.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    tracked = set(log.read_text(encoding="utf-8").splitlines())
    assert "docs/new-guide.md" in tracked
    assert NEW not in tracked
    assert {".github/CODEOWNERS", "mise-tasks/test", "biome.json"} <= tracked
    assert not {"REUSE.toml.stub", "REUSE.toml", "README.md"} & tracked
    assert "fix:probe" not in done.stderr
    assert "lint:scaffold-assembly: 1 fixer(s) then 1 gate task(s), all green" in (
        done.stdout
    )
