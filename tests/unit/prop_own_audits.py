"""own_audits.py's matrix, on the tasks any repository could define.

- `main` (V): the audits listed are those the root config and `mise-tasks`
  define, by the name each has there, the config's over the file's; none
  that is hidden, none of a belt audit's name, none from an untracked file.
- `main` (R): a root config that is any TOML at all is a matrix or a
  refusal that names it.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import mise_config, own_audits
from tests.support import planted, prop_toml

if TYPE_CHECKING:
    from tests.support import shared as support

# Names of the repository's own, one of a belt audit's, and others of no audit.
NAMES = ["audit:own", "audit:zz", "audit:mutants", "audit", "lint:audit", "test"]
# Whether a definition hides its task; None where it does not say.
HIDDEN = st.sampled_from([True, False, None])
TASKS = st.dictionaries(st.sampled_from(NAMES), HIDDEN)
# As files, no name is the directory of another.
FILES = st.dictionaries(st.sampled_from([n for n in NAMES if n != "audit"]), HIDDEN)


def body(*, hide: bool | None) -> str:
    """Write a task file.

    Returns:
        Its text.

    """
    said = "" if hide is None else f"#MISE hide={json.dumps(hide)}\n"
    return f"#!/usr/bin/env bash\n{said}true\n"


@given(TASKS, FILES)
def test_the_repositorys_own_visible_audits_are_the_matrix(
    track: support.Track, tables: dict[str, bool | None], files: dict[str, bool | None]
) -> None:
    """Sorted, one row each."""
    stanzas: dict[str, object] = {
        name: {"run": "true"} | ({} if hide is None else {"hide": hide})
        for name, hide in tables.items()
    }
    planting = {"mise.toml": prop_toml.written({"tasks": stanzas})}
    for name, hide in files.items():
        planting[f"mise-tasks/{name.replace(':', '/')}"] = body(hide=hide)
    with planted.tree(track, planting) as root:
        planted.write(root, {"mise-tasks/audit/untracked": body(hide=None)})
        status, out, err = planted.ended(lambda: own_audits.main([]))
    belts = {name for name in mise_config.belt_tasks() if name.startswith("audit:")}
    assert "audit:mutants" in belts
    own = [
        {"task": name}
        for name, hide in sorted({**files, **tables}.items())
        if name.startswith("audit:") and name not in belts and not hide
    ]
    said = "true" if own else "false"
    listed = json.dumps(own, separators=(",", ":"))
    assert (status, out, err) == (0, f"any={said}\ntasks={listed}\n", "")


@given(prop_toml.document("tasks", "env", "include"))
def test_any_root_config_is_a_matrix_or_a_refusal(
    track: support.Track, doc: dict[str, object]
) -> None:
    """Never an empty list for a config that does not read."""
    with planted.tree(track, {"mise.toml": prop_toml.written(doc)}):
        status, out, err = planted.ended(lambda: own_audits.main([]))
    if status:
        assert (status, out) == (1, "")
        assert "mise.toml: " in err
    else:
        assert out.startswith(("any=true\ntasks=[", "any=false\ntasks=[]\n"))
