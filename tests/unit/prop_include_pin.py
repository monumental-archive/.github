"""include_pin.py's verdict, on configs whose includes nobody wrote down.

- `main` (V): whatever the tree's mise configs include, in whichever of them,
  it passes exactly where the belt's tools, its tasks and `mise-tasks` are
  included, everything of the canon's is at the stub's commit, no other
  remote is named and no other place holds tasks; else it names every entry
  that breaks that, each by its file.
- `main` (R): a config that is any TOML at all, or none, is a pass or a
  refusal that ends 1.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import identity, include_pin
from tests.support import planted, prop_toml

if TYPE_CHECKING:
    from tests.support import shared as support

STUB = "a" * 40
MOVED = "b" * 40
TOOLS, TASKS = "mise/include/base.toml", "mise/tasks"
CONFIGS = st.sampled_from([
    "mise.toml",
    "mise.rust.toml",
    ".mise.toml",
    ".config/mise.toml",
    ".config/mise/conf.d/x.toml",
    "mise/config.toml",
])
# One entry: a path of the canon's at a commit, `None` for at none, or an
# entry that is no path of the canon's, under the commit "".
Entry = tuple[str, str | None]
BELTS = st.tuples(
    st.sampled_from([TOOLS, TASKS, "mise/include/rust.toml", "mise/tasks/lint"]),
    st.sampled_from([STUB, STUB, STUB, MOVED, None]),
)
REMOTE = st.sampled_from([
    f"git::https://github.com/o/r.git//{TASKS}?ref={STUB}",
    "oci::ghcr.io/o/tasks:latest",
    "{{ x }}/tasks",
])
LOCAL = st.sampled_from(["mise-tasks", "other", "./mise-tasks", "tasks.toml"])
ELSE = st.tuples(REMOTE | LOCAL, st.just(""))
ENTRIES: st.SearchStrategy[list[Entry]] = st.lists(BELTS | ELSE, max_size=3)
# A config's `include`, and its `[task_config] includes`.
Lists = tuple[list[Entry], list[Entry]]
GOOD: Lists = ([(TOOLS, STUB)], [(TASKS, STUB), ("mise-tasks", "")])


def spelled(entry: Entry) -> str:
    """Write an entry as a config has it.

    Returns:
        The entry's text.

    """
    path, ref = entry
    if ref == "":
        return path
    at = "" if ref is None else f"?ref={ref}"
    return f"git::https://github.com/{identity.repository()}.git//{path}{at}"


def config(lists: Lists) -> str:
    """Write a config of these includes.

    Returns:
        The TOML text.

    """
    include, tasks = ([spelled(entry) for entry in entries] for entries in lists)
    return prop_toml.written({"include": include, "task_config": {"includes": tasks}})


def remote(entry: Entry) -> bool:
    """Say whether an entry is another tree's.

    Returns:
        True for one of the canon's and for any other remote.

    """
    return entry[1] != "" or "::" in entry[0] or "{" in entry[0]


def broken(name: str, lists: Lists) -> list[str]:
    """Name what one config includes that it may not.

    Returns:
        Each finding's line.

    """
    include, tasks = lists
    lines: list[str] = []
    for path, ref in filter(remote, (*include, *tasks)):
        if ref == "":
            lines.append(f"  {name}: {path}, which is not the canon's")
        elif ref != STUB:
            lines.append(f"  {name}: {path} at {ref or 'no commit'}")
    lines += [
        f"  {name}: {spelled(entry)}, which is neither the belt's tasks nor mise-tasks"
        for entry in tasks
        if (entry[0] not in {TASKS, "mise-tasks"}
        and (entry[1] or not remote(entry)))
        or (entry[1] is None and entry[0] != TASKS)
    ]
    return lines


@given(
    st.dictionaries(CONFIGS, st.tuples(ENTRIES, ENTRIES), max_size=3),
    st.none() | CONFIGS,
    st.sampled_from(["o/consumer", ""]),
)
def test_the_belt_is_the_stubs_and_the_tasks_have_no_third_place(
    track: support.Track, drawn: dict[str, Lists], held: str | None, repository: str
) -> None:
    """`held` names a config that includes all a gate needs; "" is the canon's run."""
    configs = {**drawn, held: GOOD} if held else drawn
    canon = not repository
    with (
        planted.tree(track, {name: config(x) for name, x in configs.items()}),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setenv("GITHUB_REPOSITORY", repository or identity.repository())
        patched.setenv("MISE_TASK_NAME", "plan")
        status, out, err = planted.ended(lambda: include_pin.main([STUB]))
    include = [entry for lists in configs.values() for entry in lists[0]]
    tasks = [entry for lists in configs.values() for entry in lists[1]]
    paths = {path for path, ref in (*include, *tasks) if ref != ""}
    own = {"mise-tasks"} if ("mise-tasks", "") in tasks else set[str]()
    lines = [
        f"  no mise config includes {path}"
        for path in (TOOLS, TASKS, "mise-tasks")
        if path not in paths | own
    ]
    for name, lists in configs.items():
        lines += broken(name, lists)
    if canon or not lines:
        count = len(list(filter(remote, (*include, *tasks))))
        said = f"include-pin: {count} entries at {STUB}, the gate stub's commit\n"
        itself = "include-pin: the canon includes the belt from its own tree\n"
        assert (status, out, err) == (0, itself if canon else said, "")
        return
    head, *found = err.splitlines()
    assert (status, out) == (1, "")
    assert head.startswith("::error::plan: the belt this repository includes is not")
    assert sorted(found[:-1]) == sorted(lines)


@given(prop_toml.document("include", "task_config", "tools", "tasks"))
def test_any_config_is_a_refusal(track: support.Track, doc: dict[str, object]) -> None:
    """None drawn includes the belt; the config is named where it is refused."""
    with (
        planted.tree(track, {"mise.toml": prop_toml.written(doc)}),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setenv("GITHUB_REPOSITORY", "o/consumer")
        patched.setenv("MISE_TASK_NAME", "plan")
        status, out, err = planted.ended(lambda: include_pin.main([STUB]))
    assert (status, out) == (1, "")
    assert "mise.toml" in err or "no mise config includes" in err
