"""task_names.py's verdict, on the tasks any repository could define.

- `main` (V): it passes exactly where no file of `mise-tasks` and no table
  of any config mise reads takes a belt task's name, but for a table that
  sets `mise_env` alone on a task that runs the repository's toolchain; each
  one that does is named, by its file.
- `main` (R): a config that is any TOML at all is a verdict or a refusal.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import identity, mise_config, task_names
from tests.support import planted, prop_toml

if TYPE_CHECKING:
    from tests.support import shared as support

# A belt task that runs the repository's toolchain, two that do not, one of
# them a group's own, and names no belt task has.
TOOLCHAIN = "lint:rust"
HELD = ["lint:dco", "ci"]
OWN = ["test", "lint:own", "dco"]
NAMES = st.sampled_from([TOOLCHAIN, *HELD, *OWN])
KEYS: st.SearchStrategy[dict[str, object]] = st.dictionaries(
    st.sampled_from(["mise_env", "run", "env", "file"]), st.just("x"), max_size=2
)
CONFIGS = st.sampled_from(["mise.toml", "mise.linux.toml", ".config/mise.toml"])


@given(
    files=st.dictionaries(NAMES, st.booleans(), max_size=3),
    configs=st.dictionaries(
        CONFIGS, st.dictionaries(NAMES, KEYS, max_size=3), max_size=2
    ),
    repository=st.sampled_from(["o/consumer", ""]),
)
def test_a_belt_name_is_taken_by_a_file_or_a_table(
    track: support.Track,
    files: dict[str, bool],
    configs: dict[str, dict[str, dict[str, object]]],
    repository: str,
) -> None:
    """A file at the name's path or its `_default`; "" is the canon's own run."""
    planting = {
        "/".join(["mise-tasks", *name.split(":"), *(["_default"] * default)]): "true\n"
        for name, default in files.items()
    }
    taken = {name for name in files if name not in OWN}
    lines = [f"mise-tasks/{name.replace(':', '/')}" for name in taken]
    for config, tables in configs.items():
        planting[config] = prop_toml.written({"tasks": dict[str, object](tables)})
        for name, table in tables.items():
            alone = not table.keys() - {"mise_env"}
            if name not in OWN and not (alone and name == TOOLCHAIN):
                lines.append(f'{config}: [tasks."{name}"]')
    with (
        planted.tree(track, planting),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setenv("GITHUB_REPOSITORY", repository or identity.repository())
        patched.setenv("MISE_TASK_NAME", "plan")
        status, out, err = planted.ended(lambda: task_names.main([]))
    if not repository:
        said = "task-names: the canon's tasks are the belt's own\n"
        assert (status, out, err) == (0, said, "")
        return
    if not lines:
        count = len(mise_config.belt_tasks())
        said = f"task-names: none of the belt's {count} task names is taken\n"
        assert (status, out, err) == (0, said, "")
        return
    head, *found = err.splitlines()
    assert (status, out) == (1, "")
    assert head == (
        "::error::plan: a task of this repository takes a belt task's name:"
    )
    assert len(found) == len(lines) + 1
    assert all(any(f"  {line}" in one for one in found) for line in lines)


@given(prop_toml.document("tasks", "tools"))
def test_any_config_is_a_verdict_or_a_refusal(
    track: support.Track, doc: dict[str, object]
) -> None:
    """The names drawn are no belt task's, so it passes or does not read."""
    with (
        planted.tree(track, {"mise.toml": prop_toml.written(doc)}),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setenv("GITHUB_REPOSITORY", "o/consumer")
        status, _, err = planted.ended(lambda: task_names.main([]))
    assert (status, "mise.toml: " in err) in {(0, False), (1, True)}
