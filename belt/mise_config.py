"""The one reader of a tree's tracked mise configs (#3098).

What each task is: the config that declares it, its definition, and the
file it runs. Two callers ask, and they ask different questions:

- `task_table`, the gate's plan (belt/gate_shard.py): which definition
  of a task wins, at the root. It reads where the org's repositories
  define tasks, `mise.toml`, then the files in `mise-tasks/`, then the
  belt's own config, and copies no more of mise's precedence than that:
  the plan is held to mise itself on every run.
- `task_files`, lint:task-shell (belt/task_shell.py): every task of
  every config and task file it is given, in no order of precedence,
  with the file each runs.

Both read a config through `read`, which decodes it as mise does
(#3113): a task is a table, or a string or a list that is its `run`, and
a config mise refuses is refused, by its file.

Mise itself is asked in one place, belt/mise_tasks.py, whose `Task` is
one task's definition here too. Nothing here starts a tool: the plan
runs before any is installed.

Which configs a tree has is `tree_configs`, the one list of them (#3460):
`mise.toml`, which every task runs on, and each `mise.<env>.toml`, which
holds the pins of one kind of work. What reads a repository's pins reads
every one of them, and `lock_of` names the lock mise keeps beside each.
"""

import collections
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, tracked
from belt.typed_std import required

if TYPE_CHECKING:
    from collections.abc import Mapping

    from belt.mise_tasks import Task

# Where a repository defines its tasks: its root config, and the files
# in its root task directory.
ROOT_CONFIG = "mise.toml"
# An environment's config, beside the root's: git's `*` would cross a `/`.
ENVIRONMENT_CONFIGS = ":(glob)mise.*.toml"
ROOT_TASKS = "mise-tasks/"
# mise's own task directories, beside a config's root: a file in one is
# a task named by its path, `:` for `/`, and `<group>/_default` names the
# group itself.
TASK_DIRS = (
    "mise-tasks",
    ".mise-tasks",
    "mise/tasks",
    ".mise/tasks",
    ".config/mise/tasks",
)
DEFAULT = "_default"
# The one template a stanza's `file` carries: `{{ env.NAME }}`, the
# belt's `{{ env.ORG_BELT_DIR }}`. Any other is not resolved here.
ENV_RE = re.compile(r"\{\{\s*env\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
# Where a config sits under its root: `mise/config.toml` and
# `.config/mise/conf.d/x.toml` both belong to the directory above.
CONFIG_DIRS = frozenset({"mise", ".mise", ".config", "conf.d"})


class Config(NamedTuple):
    """One mise config, decoded."""

    tasks: dict[str, Task]
    env: object  # its `env` as written: a table, an array of them, or None


def tree_configs(root: Path | None = None) -> list[str]:
    """List the tracked mise configs of the tree at `root` (#3460).

    Returns:
        The root config where the tree has one, then each environment's,
        by name.

    """
    environments = tracked.tracked(ENVIRONMENT_CONFIGS, root=root)
    return [*tracked.tracked(ROOT_CONFIG, root=root), *environments]


def lock_of(config: str) -> str:
    """Name the lock mise keeps for a config: the file beside it.

    Returns:
        `mise.rust.lock` for `mise.rust.toml`.

    """
    return f"{config.removesuffix('.toml')}.lock"


class DeclaredTask(NamedTuple):
    """One task a config or a task file declares."""

    config: str  # the declaring config, or the task file for an undeclared one
    name: str
    definition: Task
    file: Path | str | None  # the file it runs, or why its `file` names none


def read(path: Path) -> Config:
    """Decode one mise config: the one reader of its bytes (#3113).

    A task is read as mise reads it: a table is its definition, and a
    string or a list, whatever its entries, is its `run`. A value that is
    none of them is refused, as mise refuses the whole config on one.

    Returns:
        Its tasks by name, in the config's order, and its `env`.

    Raises:
        UndecodableError: its `tasks` is not a table, or a task is not a
            definition; the subject is the config's path.

    """
    data = decoded.toml_file(path)
    table = data.get("tasks", {})
    if not decoded.is_object(table):
        raise decoded.UndecodableError("tasks is not a table", subject=str(path))
    tasks: dict[str, Task] = {}
    for name, value in table.items():
        if decoded.is_object(value):
            tasks[name] = value
        elif isinstance(value, str) or decoded.is_array(value):
            tasks[name] = {"run": value}
        else:
            raise decoded.UndecodableError(
                f"task '{name}' is not a task definition", subject=str(path)
            )
    return Config(tasks, data.get("env"))


def task_table(files: list[str], root: Path, belt: Path) -> dict[str, Task]:
    """Read the tasks the tree at `root` and the belt's config define.

    `files` are the tree's tracked files. A file in `mise-tasks/` is a
    task of its own, by the name mise lists it under.

    Returns:
        Each task by name: the root config's definition, then the task
        file's, then the belt's.

    """
    layers = (
        definitions(root / ROOT_CONFIG) if ROOT_CONFIG in files else {},
        directory_tasks(files),
        definitions(belt),
    )
    return dict(collections.ChainMap(*layers))


def definitions(path: Path) -> dict[str, Task]:
    """Read the tasks one mise config defines, where it is there.

    Returns:
        Each task by name; none for a config that is not there.

    """
    return read(path).tasks if path.is_file() else {}


def directory_tasks(files: list[str]) -> dict[str, Task]:
    """Read the tasks the tracked files in the root `mise-tasks/` are.

    Returns:
        Each as a file task, by the name mise lists it under.

    """
    return {
        name: {"file": f}
        for f in files
        if f.startswith(ROOT_TASKS) and (name := task_name(f))
    }


def task_name(path: str) -> str | None:
    """Name the task a file in one of mise's task directories is.

    The path is read as components: a task directory is the first run of
    whole components equal to its own, and one that only ends in its
    name is passed over (#2465).

    Returns:
        The task's name, or None for a file in no task directory.

    """
    parts = path.split("/")
    for d in TASK_DIRS:
        own = d.split("/")
        at = next(
            (i for i in range(len(parts)) if parts[i : i + len(own)] == own), None
        )
        rest = "" if at is None else "/".join(parts[at + len(own) :])
        if rest:
            name = rest.replace("/", ":")
            return name.removesuffix(f":{DEFAULT}") if name != DEFAULT else None
    return None


def config_root(path: Path) -> Path:
    """Return the directory a mise config resolves its task paths against.

    Returns:
        The config's directory, above any `mise/`, `.config/` or
        `conf.d/` it sits in.

    """
    return next(d for d in path.parents if d.name not in CONFIG_DIRS)


def resolved(raw: str, path: Path, env: Mapping[str, str]) -> Path | str:
    """Resolve a stanza's `file` as mise does: its env, then its root.

    Returns:
        The task file's path, or what stops it resolving.

    """

    def value(match: re.Match[str]) -> str:
        return env[required(match, 1)]

    try:
        text = ENV_RE.sub(value, raw)
    except KeyError:
        return f'`file = "{raw}"` names a variable this environment does not set'
    if "{{" in text or "{%" in text:
        return f'`file = "{raw}"` carries a template this lint cannot resolve'
    # An absolute path joins as itself.
    return config_root(path) / text


def own_belt(env: object, path: Path) -> dict[str, str]:
    """Name the belt a config is, where its own `[env]` says it is one.

    ORG_BELT_DIR is the directory of the belt config that defines it, so
    a tracked config defining it resolves `{{ env.ORG_BELT_DIR }}` to
    its own directory: the tree under review, never the belt the
    environment carries (in CI the delivered `.org-canon`, locally the
    pin's cache tree), whose files are another commit's.

    Returns:
        ORG_BELT_DIR as this config's own directory, or nothing.

    """
    tables = env if decoded.is_array(env) else [env]
    if any(decoded.is_object(t) and "ORG_BELT_DIR" in t for t in tables):
        return {"ORG_BELT_DIR": str(path.parent)}
    return {}


def file_of(task: Task, path: Path, env: Mapping[str, str]) -> Path | str | None:
    """Find the file a stanza of the config at `path` runs.

    Returns:
        The file; why its `file` names none; or None for a stanza with
        no `file`.

    """
    raw = task.get("file")
    if not isinstance(raw, str):
        return None
    target = resolved(raw, path, env)
    if isinstance(target, str) or target.is_file():
        return target
    return f"{target} is not a file"


def config_tasks(f: str) -> list[DeclaredTask]:
    """Read the tasks one mise config declares.

    Returns:
        Each task, in the config's order.

    """
    path = Path(f)
    config = read(path)
    env = {**os.environ, **own_belt(config.env, path)}
    return [
        DeclaredTask(f, name, task, file_of(task, path, env))
        for name, task in config.tasks.items()
    ]


def task_files(
    files: list[str],
) -> tuple[list[DeclaredTask], list[decoded.UndecodableError]]:
    """Read every task the configs and task files named declare.

    A task file a config's stanza names is that stanza's; one no stanza
    names is a task of its own, by its path in mise's task directory. A
    config that cannot be decoded stops only its own reading (#2500);
    with one unread, no task file is known to be undeclared, so none is
    read as a task of its own.

    Returns:
        Each task, and the refusal of each config that could not be
        decoded.

    """
    tasks: list[DeclaredTask] = []
    refused: list[decoded.UndecodableError] = []
    for f in (x for x in files if x.endswith(".toml")):
        try:
            tasks += config_tasks(f)
        except decoded.UndecodableError as err:
            refused.append(err)
    if refused:
        return tasks, refused
    claimed = {t.file.resolve() for t in tasks if isinstance(t.file, Path)}
    for f in (x for x in files if not x.endswith(".toml")):
        name = task_name(f)
        target = Path(f)
        if name is None or target.resolve() in claimed or not target.is_file():
            continue
        tasks.append(DeclaredTask(f, name, {"file": f}, target))
    return tasks, refused
