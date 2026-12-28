"""Write the mise config the gate runs a belt task under (#3550).

    belt gate-config <directory>

mise applies a config's files, settings, templates and environment before a
task's first line runs, and a pull request writes its repository's. So in the
gate a belt task runs under a config of the canon's writing, in `directory`,
outside the checkout, and mise reads nothing in the checkout as config. The
canon action (`.github/actions/canon`, its `gate-config` input) runs this from
the canon tree the run resolved, in the checkout, before any mise is started
there. It then states these to the job, in the file GITHUB_ENV names:

- MISE_CONFIG_DIR names `directory`. It is mise's directory of config and no
  single file, since mise reads an environment's file beside `mise.toml` in a
  directory alone;
- MISE_TRUSTED_CONFIG_PATHS names it too, and nothing else;
- MISE_IGNORED_CONFIG_PATHS and MISE_TASK_DISABLE_PATHS name the checkout, so
  no config and no task file in it is read, and MISE_CEILING_PATHS, so no
  `.miserc.toml` is, which mise reads before either;
- MISE_AUTO_ENV has mise read the platform's file, as the checkout's
  `.miserc.toml` would;
- ORG_GATE_CHECKOUT names the checkout: how mise_tasks.own knows it is in the
  gate.

They are the job's, so a mise that a belt command starts is held the same way.
The working directory stays the checkout: a task judges the tree it is run in.

What is written, for each mise config the repository tracks
(mise_config.tree_configs), under the same name:

- an `include` of the belt's file for that environment, by its path in this
  tree;
- the repository's own `[tools]`, which the belt's tasks run: its compilers,
  its Postgres. And the names of its `[env]` that a belt command reads, DOCUMENTED,
  each a plain string: mise renders a template in one before any task runs;
- in `mise.toml`, the belt's tasks by their path in this tree, and the settings
  and the template of a cached task that `scaffold/mise.toml` gives a
  repository;
- its lock, copied as it is, so the repository's own lock holds the belt's
  tools (#3459), and the trees `mise lock` writes for its `npm:` tools, which
  mise looks for beside it (selections.LOCK_TREES, #3280).

And the scaffold's file for Linux (#3462), which fills that template. Two of
its values are the gate's: where git keeps this checkout's files, which the
scaffold finds from `config_root`, the home directory for a config that is not
in a repository, and this tree, which a cached task reads the belt from.

A REPOSITORY'S OWN TASKS run under its own config: mise_tasks.own gives the
environment a mise is started in for one. In a clone it changes nothing.

yq, which the belt pins, writes the TOML. Exit 0 with one line; 1 where a
config does not decode or a documented name holds no plain string; 2 on a
usage error.
"""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from belt import (
    commit_scopes,
    decoded,
    findings,
    inputs,
    mise_config,
    mise_tasks,
    selections,
    sql_lint,
    tracked,
)
from belt.tree import MISE, ROOT

# The names of a repository's `[env]` that a belt command reads, each where
# scaffold/mise.toml documents it. It is the allowed set: any other name stays
# the repository's own. The fuzz toolchain's readers are
# belt/fuzz_search_rust.py and belt/coverage_measure.py.
DOCUMENTED = (commit_scopes.NAME, sql_lint.INPUT, "FUZZ_TOOLCHAIN")
# The locks mise keeps beside a tree's configs, and what it keeps beside them.
LOCKS = ("mise.lock", ":(glob)mise.*.lock", selections.LOCK_TREES)
SCAFFOLD = ROOT / "scaffold"
BASE = "base"

type Table = dict[str, object]


def documented(table: Table, config: Path) -> Table:
    """Read the names of a config's `[env]` that a belt command reads.

    Returns:
        Each that is there, and its value.

    Raises:
        findings.RefusedError: one is not a plain string; the subject is
            the config.

    """
    found = {name: table[name] for name in DOCUMENTED if name in table}
    for name, value in found.items():
        if not isinstance(value, str) or "{" in value:
            raise findings.RefusedError(
                f"[env] {name} is not a plain string",
                ["the gate carries its text to the belt, and renders no template"],
                subject=str(config),
            )
    return found


def carried(config: Path) -> Table:
    """Read what a belt task is given of one of the repository's configs.

    Returns:
        Its `[tools]`, and the documented names of its `[env]`.

    Raises:
        decoded.UndecodableError: a table has another shape; the subject is
            the config.

    """
    data = decoded.toml_file(config)
    try:
        tools = decoded.as_object(data.get("tools", {}), "tools")
        env = decoded.as_object(data.get("env", {}), "env")
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject=str(config)) from err
    return {"tools": tools, "env": documented(env, config)}


def included(environment: str) -> Table:
    """Name the belt's file for an environment, the root's for none.

    Returns:
        The `include` of it; empty where the belt has none, as for pgrx.

    """
    file = MISE / "include" / f"{environment or BASE}.toml"
    return {"include": [file.as_posix()]} if file.is_file() else {}


def stated() -> Table:
    """Read what the root config states beside its tools.

    Returns:
        The belt's tasks, and the scaffold's settings and template.

    """
    scaffold = decoded.toml_file(SCAFFOLD / mise_config.ROOT_CONFIG)
    return {
        "settings": scaffold["settings"],
        "task_config": {"includes": [(MISE / "tasks").as_posix()]},
        "task_templates": scaffold["task_templates"],
    }


def platform(checkout: Path) -> Table:
    """Read the scaffold's file for Linux, as the gate's cached tasks need it.

    Returns:
        It, with git's own paths stated and this tree among what is read.

    """
    config = decoded.toml_file(SCAFFOLD / mise_config.PLATFORM_CONFIG)
    templates = decoded.as_object(config["task_templates"], "task_templates")
    cached = decoded.as_object(templates["cached"], "cached")
    reads = decoded.as_array(cached["allow_read"], "allow_read")
    ask = ["rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"]
    said = tracked.answer("say where it keeps its files", ask).decode()
    git_dir, common = said.splitlines()
    names = {
        "git_file": ".git" if (checkout / ".git").is_file() else "",
        "git_dir": git_dir,
        "git_common_dir": common,
    }
    reading = cached | {"allow_read": [*reads, ROOT.as_posix()]}
    return config | {"vars": names, "task_templates": templates | {"cached": reading}}


def write(path: Path, table: Table) -> None:
    """Write one config, as TOML.

    Raises:
        findings.RefusedError: yq is missing, or refused it.

    """
    argv = ["yq", "--input-format=json", "--output-format=toml"]
    try:
        done = subprocess.run(
            argv, input=json.dumps(table).encode(), capture_output=True
        )
    except FileNotFoundError as err:
        raise findings.RefusedError("yq is not on PATH") from err
    if done.returncode:
        raise findings.RefusedError(
            f"yq could not write it: {done.stderr.decode().strip()}", subject=str(path)
        )
    path.write_bytes(done.stdout)


def main(argv: list[str]) -> int:
    """Write the configs, and state to the job what holds its mise to them.

    Returns:
        0.

    """
    parser = argparse.ArgumentParser(
        prog="belt gate-config", description=__doc__.splitlines()[0]
    )
    parser.add_argument("directory", type=Path, help="where to write, made if absent")
    directory: Path = parser.parse_args(argv).directory
    directory.mkdir(parents=True, exist_ok=True)
    checkout = Path.cwd()
    for name in mise_config.tree_configs():
        root = stated() if name == mise_config.ROOT_CONFIG else {}
        belt = included(mise_config.environment_of(name))
        write(directory / name, belt | root | carried(Path(name)))
    for lock in tracked.tracked(*LOCKS):
        copy = directory / lock
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(lock, copy)
    write(directory / mise_config.PLATFORM_CONFIG, platform(checkout))
    held = mise_tasks.held(directory.absolute(), checkout)
    with Path(inputs.required("GITHUB_ENV")).open("a", encoding="utf-8") as job:
        job.writelines(f"{name}={value}\n" for name, value in held.items())
    print(f"gate-config: mise reads {directory}, and nothing in {checkout}")
    return 0
