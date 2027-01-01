"""The one reader of a tree's tracked mise configs and task files (#3098).

What each task is: the file that declares it, its definition, and the
file it runs. Two callers ask, and they ask different questions:

- `task_table`, the gate's plan (belt/gate_shard.py): which definition
  of a task wins, at the root. It reads where the org's repositories
  define tasks, `mise.toml`, then the files in `mise-tasks/`, then the
  belt's own `mise/tasks`, and copies no more of mise's precedence than
  that: the plan is held to mise itself on every run.
- `task_files`, lint:task-shell (belt/task_shell.py): every task of
  every config and task file it is given, in no order of precedence,
  with the file each runs.

A config is read through `read`, which decodes it as mise does (#3113):
a task is a table, or a string or a list that is its `run`, and a config
mise refuses is refused, by its file. A task file's definition is its
`#MISE` header (`header`, #3459), the TOML mise reads there.

And what a config pins: `tools`, its own `[tools]` over those of the
files its `include` names. A repository includes the belt's at the sha
its gate stub pins, and this package runs from that same tree
(lint:canon-pins holds the two together), so the belt's file is read
here, beside the package, and never fetched.

Mise itself is asked in one place, belt/mise_tasks.py, whose `Task` is
one task's definition here too. Nothing here starts a tool: the plan
runs before any but the belt's Python is installed.

Which configs a tree has is `tree_configs`, the one list of them (#3460):
`mise.toml`, which every task runs on, and each `mise.<env>.toml`, which
holds the pins of one kind of work. What reads a repository's pins reads
every one of them, and `lock_of` names the lock mise keeps beside each.
PLATFORM_CONFIG has a name of that form and is none of them (#3462): mise
reads it by the system it runs on, so to name it in `MISE_ENV` would have
every other system read what holds on Linux alone. It pins no tool.

mise runs a task on the base alone, and says nothing, where the tree has no
file for an environment the task names. So whatever refuses a tool that is
missing names that file (#3589): with `untracked` where it knows the tool's
environment, and with `lacking`, which reads the running task's, where it does
not.
"""

import collections
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, tracked
from belt.tree import MISE, ROOT

if TYPE_CHECKING:
    from collections.abc import Callable

    from belt.mise_tasks import Task

# The mise configs a repository can carry (#1406, #3158), as pathspecs:
# the ones jdx/mise-action v5.2.7 reads for its own cache key
# (src/config-hash.ts MISE_CONFIG_FILE_PATTERNS, in its order), then the
# files the canon includes from its own tree (#3459).
MISE_CONFIGS = (
    ".config/mise/conf.d/*.toml",
    ".config/mise/conf.d/*/mise*.toml",
    ".config/mise/config.toml",
    ".config/mise/config.lock",
    ".config/mise/config.*.toml",
    ".config/mise/config.*.lock",
    ".config/mise/mise.toml",
    ".config/mise/mise.*.toml",
    ".config/mise/mise.lock",
    ".config/mise/mise.*.lock",
    ".config/mise.toml",
    ".config/mise.lock",
    ".config/mise.*.toml",
    ".config/mise.*.lock",
    ".mise/conf.d/*.toml",
    ".mise/conf.d/*/mise*.toml",
    ".mise/config.toml",
    ".mise/config.lock",
    ".mise/config.*.toml",
    ".mise/config.*.lock",
    "mise/conf.d/*.toml",
    "mise/conf.d/*/mise*.toml",
    "mise/config.toml",
    "mise/config.lock",
    "mise/config.*.toml",
    "mise/config.*.lock",
    ".mise.toml",
    ".mise.lock",
    ".mise.*.toml",
    ".mise.*.lock",
    "mise.toml",
    "mise.lock",
    "mise.*.toml",
    "mise.*.lock",
    ".tool-versions",
    "mise/include/*.toml",
)
# The configs mise reads at a repository's root (#3459): an include in any
# of them is one mise takes.
MISE_TOML = tuple(p for p in MISE_CONFIGS if p.endswith(".toml"))
# Where a repository defines its tasks: its root config, and the files
# in its root task directory.
ROOT_CONFIG = "mise.toml"
# An environment's config, beside the root's: git's `*` would cross a `/`.
ENVIRONMENT_CONFIGS = ":(glob)mise.*.toml"
# What mise reads on Linux alone, by `auto_env` (#3462): no environment.
PLATFORM_CONFIG = "mise.linux.toml"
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
# One `#MISE` header line of a task file, `# MISE` and `# [MISE]` too, as
# mise reads it: what follows the word is TOML.
HEADER = re.compile(r"#\s*(?:MISE|\[MISE\])\s(.*)")
# The line a belt task's own file carries where the task runs the repository's
# toolchain or its code: its compiler, its test runner, its installed
# dependencies (#3550). The gate starts such a task through the repository's
# config, and every other under one of its own (belt/gate_config.py).
TOOLCHAIN = "# gate: repository-toolchain"
# The line a repository's own test task carries in its file where it is a
# nextest run that takes its platform's one build (#4014, belt/gate_shard.py).
PLATFORM_BUILD = "# gate: platform-build"
# An `include` of a file of the belt's: which file of `mise/include/`.
BELT_INCLUDE = re.compile(r"git::https://[^?]+\.git//mise/include/([^/?]+)\?ref=")
# Where a config sits under its root: `mise/config.toml` and
# `.config/mise/conf.d/x.toml` both belong to the directory above.
CONFIG_DIRS = frozenset({"mise", ".mise", ".config", "conf.d"})


class Config(NamedTuple):
    """One mise config, decoded."""

    tasks: dict[str, Task]
    env: dict[str, object]  # its own `[env]`, each value as written
    tools: dict[str, object]  # its own `[tools]`, each value as written
    include: list[str]  # the entries of its `include`
    task_includes: list[str]  # the entries of its `[task_config] includes`


class RemoteEntry(NamedTuple):
    """One entry of a config that mise may read from another tree."""

    written: str
    path: str  # which file or directory of the canon's tree; "" for any other
    ref: str  # the commit it is taken at; "" where it names none


def tree_configs(root: Path | None = None) -> list[str]:
    """List the tracked mise configs of the tree at `root` (#3460).

    Returns:
        The root config where the tree has one, then each environment's,
        by name; never PLATFORM_CONFIG.

    """
    environments = {*tracked.tracked(ENVIRONMENT_CONFIGS, root=root)}
    return [
        *tracked.tracked(ROOT_CONFIG, root=root),
        *sorted(environments - {PLATFORM_CONFIG}),
    ]


def lock_of(config: str) -> str:
    """Name the lock mise keeps for a config: the file beside it.

    Returns:
        `mise.rust.lock` for `mise.rust.toml`.

    """
    return f"{config.removesuffix('.toml')}.lock"


def environment_of(name: str) -> str:
    """Name the environment a config, or its lock, belongs to.

    Returns:
        `rust` for `mise.rust.toml` and `mise.rust.lock`, "" for the root's.

    """
    return Path(name).stem.removeprefix("mise").removeprefix(".")


def lock_command(lock: str, *args: str) -> str:
    """Spell the `mise lock` a person runs to write one lock.

    Returns:
        It, under the environment whose lock this is: a plain one writes the
        root's alone.

    """
    named = environment_of(lock)
    under = [f"MISE_ENV={named}"] if named else []
    return " ".join([*under, "mise lock", *args])


def environments(task: Task) -> list[str]:
    """Name the environments a task runs in, its `mise_env` (#3460).

    mise takes several with a comma between them, trims nothing, and lists
    a task that names none with a null.

    Returns:
        Each name; none for a task that names none.

    """
    named = task.get("mise_env")
    return named.split(",") if isinstance(named, str) else []


class DeclaredTask(NamedTuple):
    """One task a config or a task file declares."""

    config: str  # the declaring config, or the task file for an undeclared one
    name: str
    definition: Task
    file: Path | str | None  # the file it runs, or why its `file` names none


def loaded[T](path: Path, load: Callable[[Path], T]) -> T:
    """Load a file mise reads, or refuse it by its path.

    A config can name an `include` that is not there, and mise refuses the
    config then: `load`'s refusal says it, in the system's words.

    Returns:
        What `load` returns.

    Raises:
        UndecodableError: `load` refused the file; the words are its own,
            the subject the path.

    """
    try:
        return load(path)
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject=str(path)) from err


def read(path: Path) -> Config:
    """Decode one mise config: the one reader of its bytes (#3113).

    One that cannot be read, or that mise refuses, is `loaded`'s refusal.

    Returns:
        Its tasks by name, in the config's order, its own variables and
        tools, and what it includes.

    """
    return loaded(path, _config)


def _config(path: Path) -> Config:
    """Read what a config's document holds.

    A task is read as mise reads it: a table is its definition, and a
    string or a list, whatever its entries, is its `run`. A value that is
    none of them is refused, as mise refuses the whole config on one.

    Returns:
        The config.

    Raises:
        UndecodableError: its `tasks`, `env`, `tools` or `include` has another
            shape, or a task is not a definition.

    """
    data = decoded.toml_file(path)
    table = data.get("tasks", {})
    if not decoded.is_object(table):
        raise decoded.UndecodableError("tasks is not a table")
    tasks: dict[str, Task] = {}
    for name, value in table.items():
        if decoded.is_object(value):
            tasks[name] = value
        elif isinstance(value, str) or decoded.is_array(value):
            tasks[name] = {"run": value}
        else:
            raise decoded.UndecodableError(f"task '{name}' is not a task definition")
    task_config = decoded.as_object(data.get("task_config", {}), "task_config")
    return Config(
        tasks,
        env=decoded.as_object(data.get("env", {}), "env"),
        tools=decoded.as_object(data.get("tools", {}), "tools"),
        include=strings(data, "include"),
        task_includes=strings(task_config, "includes"),
    )


def strings(table: dict[str, object], key: str) -> list[str]:
    """Read a key that is a list of strings, absent for none.

    Returns:
        The strings.

    """
    listed = decoded.as_array(table.get(key, []), key)
    return [decoded.as_str(entry, f"an entry of {key}") for entry in listed]


def remote_entries(path: Path, canon: str) -> list[RemoteEntry]:
    """Read what a config takes from another tree, tools and tasks alike.

    The canon's address has one form here, the scaffold's. mise reads
    more, `git::`, `oci::` and `zip::`, and renders an entry as a template
    first, so an entry with a template's brace may be any of them.

    Returns:
        Each entry that is no local path, in order.

    """
    config = read(path)
    named = re.compile(
        rf"git::https://github\.com/{re.escape(canon)}\.git"
        r"//((?:[^?/{]+/)*[^?/{]+)(?:\?ref=([^{]*))?"
    )
    found: list[RemoteEntry] = []
    for entry in (*config.include, *config.task_includes):
        if own := named.fullmatch(entry):
            found.append(RemoteEntry(entry, own[1], own[2] or ""))
        elif "::" in entry or "{" in entry:
            found.append(RemoteEntry(entry, "", ""))
    return found


def included(path: Path) -> list[Path]:
    """Name the files a config's `include` merges into it, in order.

    A local entry is read from the config's directory, as mise reads it.
    The belt's is this package's own copy: the same file of the same
    commit. An entry that is neither is refused, by the config.

    Returns:
        Each file.

    """
    return loaded(path, _included)


def _included(path: Path) -> list[Path]:
    """Resolve each entry of a config's `include`.

    Returns:
        Each file.

    Raises:
        UndecodableError: an entry is no file of the belt's and no local path.

    """
    files: list[Path] = []
    for entry in read(path).include:
        belt = BELT_INCLUDE.match(entry)
        local = entry if belt is None else belt[1]
        file = decoded.as_path(local, "an entry of include")
        if belt is not None:
            files.append(MISE / "include" / file)
        elif "::" in entry:
            raise decoded.UndecodableError(
                f"includes {entry}, which is no file of the belt's"
            )
        else:
            files.append(path.parent / file)
    return files


def tools(path: Path) -> dict[str, object]:
    """Read every tool a config pins, those it includes under its own.

    Returns:
        Each tool's value as written, the later of two files' winning.

    """
    found: dict[str, object] = {}
    for file in (*included(path), path):
        found |= read(file).tools
    return found


def belt_tools(belt: Path = MISE) -> dict[str, object]:
    """Read every tool the belt pins, whichever of its files a tree includes.

    Returns:
        Each tool's value as written.

    """
    found: dict[str, object] = {}
    for file in sorted((belt / "include").glob("*.toml")):
        found |= read(file).tools
    return found


def header(path: Path) -> Task:
    """Read a task file's `#MISE` header, the TOML its lines hold.

    A file that cannot be read, or whose header is not TOML, is `loaded`'s
    refusal.

    Returns:
        The task's definition, without the file itself.

    """
    return loaded(path, _header)


def _header(path: Path) -> Task:
    """Decode the lines a task file's header is.

    Returns:
        The table they are.

    """
    lines = map(HEADER.match, decoded.lines(decoded.text_file(path)))
    text = "\n".join(line[1] for line in lines if line is not None)
    return decoded.load_toml(text.encode())


def task_table(files: list[str], root: Path) -> dict[str, Task]:
    """Read the tasks the tree at `root` and the belt define.

    `files` are the tree's tracked files.

    Returns:
        Each task by name: the root config's definition, then the task
        file's, then the belt's.

    """
    layers = (
        read(root / ROOT_CONFIG).tasks if ROOT_CONFIG in files else {},
        root_tasks(files, root),
        belt_tasks(),
    )
    return dict(collections.ChainMap(*layers))


def belt_tasks() -> dict[str, Task]:
    """Read the tasks the belt defines: every file in its `mise/tasks`.

    Returns:
        Each as a file task, by the name mise lists it under.

    """
    paths = sorted(p for p in (MISE / "tasks").rglob("*") if p.is_file())
    return directory_tasks([p.relative_to(ROOT).as_posix() for p in paths], ROOT)


# How a person writes a tree's locks (#3932): MISE_LOCKED=0 since a locked mise
# starts no task once a pin has moved.
WRITE_LOCKS = "MISE_LOCKED=0 mise run belt -- lock-follow"


def untracked(environment: str) -> list[str]:
    """Say that the tree has no file for an environment, and how it gets one.

    The detail of a refusal for a missing tool of that environment (#3589).

    Returns:
        The one line; none where the tree tracks the file.

    """
    config = f"mise.{environment}.toml"
    if tracked.has(config):
        return []
    said = (
        f"the tree tracks no {config}, which holds the {environment} tools:"
        " `git add` an empty one, run `mise run fix:canon-files`, then"
        f" `{WRITE_LOCKS}`"
    )
    return [said]


def lacking() -> list[str]:
    """Say which environments the running belt task names and the tree lacks.

    For a refusal that does not know which environment its tool is of. The
    task is the one mise is running (MISE_TASK_NAME), and what it names is
    read from its own file's header.

    Returns:
        `untracked`'s line for each; none where the task names no environment,
        or no belt task is running.

    """
    name = os.environ.get("MISE_TASK_NAME")
    if name is None:
        return []
    named = environments(belt_tasks().get(name, {}))
    return [line for each in named for line in untracked(each)]


def toolchain_tasks() -> set[str]:
    """Name the belt's tasks that run the repository's toolchain or its code.

    Said by TOOLCHAIN in the task's own file, in the tree this package runs
    from, and by nothing a repository writes.

    Returns:
        The names.

    """
    return carrying(TOOLCHAIN, belt_tasks(), ROOT)


def platform_build_tasks(files: list[str], root: Path) -> set[str]:
    """Name the tasks of the tree at `root` that run from a platform's build.

    Said by PLATFORM_BUILD in the task's own file (#4014). `files` are the
    tree's tracked files.

    Returns:
        The names.

    """
    return carrying(PLATFORM_BUILD, root_tasks(files, root), root)


def carrying(line: str, tasks: dict[str, Task], root: Path) -> set[str]:
    """Name the file tasks whose own file carries a line, `root` their tree.

    Returns:
        The names.

    """
    return {
        name
        for name, task in tasks.items()
        if line in decoded.lines(decoded.text_file(root / str(task["file"])))
    }


def root_tasks(files: list[str], root: Path) -> dict[str, Task]:
    """Read the tasks the files of ROOT_TASKS are, of the tree's tracked files.

    Returns:
        Each as a file task, by the name mise lists it under.

    """
    return directory_tasks([f for f in files if f.startswith(ROOT_TASKS)], root)


def directory_tasks(files: list[str], root: Path) -> dict[str, Task]:
    """Read the tasks some files of a task directory at the root are.

    Returns:
        Each as a file task under its header, by the name mise lists it
        under.

    """
    return {
        name: {**header(root / f), "file": f} for f in files if (name := task_name(f))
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


def file_of(task: Task, path: Path) -> Path | str | None:
    """Find the file a stanza of the config at `path` runs.

    An absolute path stands as itself.

    Returns:
        The file; why its `file` names none; or None for a stanza with
        no `file`.

    """
    raw = task.get("file")
    if not isinstance(raw, str):
        return None
    if "{{" in raw or "{%" in raw:
        return f'`file = "{raw}"` carries a template this lint cannot resolve'
    try:
        target = config_root(path) / decoded.as_path(raw, f'`file = "{raw}"`')
    except decoded.UndecodableError as err:
        return str(err)
    return target if target.is_file() else f"{target} is not a file"


def config_tasks(f: str) -> list[DeclaredTask]:
    """Read the tasks one mise config declares.

    Returns:
        Each task, in the config's order.

    """
    path = Path(f)
    return [
        DeclaredTask(f, name, task, file_of(task, path))
        for name, task in read(path).tasks.items()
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
        tasks.append(DeclaredTask(f, name, {**header(target), "file": f}, target))
    return tasks, refused
