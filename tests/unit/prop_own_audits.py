"""own_audits.py's matrix, on the tasks any repository could define.

- `main` (V): the audits listed are those the root config and `mise-tasks`
  define, by the name each has there, the config's over the file's, each on
  every Linux platform `shards.toml` names and on the default where it names
  none, no two rows of one name; none that is hidden, none of a belt audit's
  name, none from an untracked file.
- `main` (R): a root config that is any TOML at all is a matrix or a
  refusal that names it.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import gate_table, mise_config, own_audits
from tests.support import prop_toml, trees
from tests.support.ended import ended
from tests.support.workflow_command import read_back, runner_in

# Names of the repository's own, one of a belt audit's, and others of no audit.
NAMES = ["audit:own", "audit:zz", "audit:mutants", "audit", "lint:audit", "test"]
# Whether a definition hides its task; None where it does not say.
HIDDEN = st.sampled_from([True, False, None])
TASKS = st.dictionaries(st.sampled_from(NAMES), HIDDEN)
# As files, no name is the directory of another.
FILES = st.dictionaries(st.sampled_from([n for n in NAMES if n != "audit"]), HIDDEN)
# The platforms `shards.toml` names; none is a tree without the file.
PLATFORMS = st.lists(
    st.sampled_from(["linux-x64", "linux-arm64", "macos-arm64", "windows-x64"]),
    unique=True,
)


def body(*, hide: bool | None) -> str:
    """Write a task file.

    Returns:
        Its text.

    """
    said = "" if hide is None else f"#MISE hide={json.dumps(hide)}\n"
    return f"#!/usr/bin/env bash\n{said}true\n"


def wrote() -> tuple[int, list[tuple[str, str]], str]:
    """Run the command as the job's step does, its output file the runner's.

    Returns:
        Its status, each output as the runner reads it back, and its standard
        error.

    """
    with (
        tempfile.TemporaryDirectory() as beside,
        pytest.MonkeyPatch.context() as patched,
    ):
        runner = runner_in(Path(beside), patched)
        status, out, err = ended("own-audits", lambda: own_audits.main([]))
        assert not out
        return status, read_back(runner.outputs()), err


@given(TASKS, FILES, PLATFORMS)
def test_the_visible_audits_of_the_repository_are_the_matrix(
    tables: dict[str, bool | None],
    files: dict[str, bool | None],
    platforms: list[str],
) -> None:
    """Sorted, one row each on each Linux platform."""
    stanzas: dict[str, object] = {
        name: {"run": "true"} | ({} if hide is None else {"hide": hide})
        for name, hide in tables.items()
    }
    planting = {"mise.toml": prop_toml.written({"tasks": stanzas})}
    for name, hide in files.items():
        planting[f"mise-tasks/{name.replace(':', '/')}"] = body(hide=hide)
    if platforms:
        planting[gate_table.FILE] = prop_toml.written({"platforms": platforms})
    untracked = {"mise-tasks/audit/untracked": body(hide=None)}
    with trees.standing(planting, untracked=untracked):
        status, found, err = wrote()
    belts = {name for name in mise_config.belt_tasks() if name.startswith("audit:")}
    assert "audit:mutants" in belts
    linux = [each for each in platforms if each.startswith("linux-")] or ["linux-x64"]
    images = gate_table.images()
    own = [
        {
            "task": name,
            "name": name if len(linux) == 1 else f"{name} ({platform})",
            "image": images[platform],
        }
        for name, hide in sorted({**files, **tables}.items())
        if name.startswith("audit:") and name not in belts and not hide
        for platform in linux
    ]
    assert len({row["name"] for row in own}) == len(own)
    said = "true" if own else "false"
    listed = json.dumps(own, separators=(",", ":"))
    assert (status, found, err) == (0, [("any", said), ("tasks", listed)], "")


@given(prop_toml.document("tasks", "env", "include"))
def test_any_root_config_is_a_matrix_or_a_refusal(doc: dict[str, object]) -> None:
    """Never an empty list for a config that does not read."""
    with trees.standing({"mise.toml": prop_toml.written(doc)}):
        status, found, err = wrote()
    if status:
        assert (status, found) == (1, [])
        assert "mise.toml: " in err
    else:
        assert [name for name, _ in found] == ["any", "tasks"]
