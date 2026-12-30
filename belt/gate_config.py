"""Write the mise config the gate starts the belt's own checks under (#3550).

    belt gate-config <directory>

mise applies a config's files, settings, templates and environment before a
task's first line runs, and a pull request writes its repository's. So in the
gate a belt task that starts only tools the belt pins runs under a config of
the canon's writing, in `directory`, outside the checkout, and mise reads
nothing in the checkout as config for it. The canon action
(`.github/actions/canon`, its `gate-config` input) runs this from the canon
tree the run resolved, in the checkout, before any mise is started there. It
then states what holds a mise to it (own_config.held) to the job, in the file
GITHUB_ENV names, so a mise that a belt command starts is held the same way:

- MISE_CONFIG_DIR names `directory`. It is mise's directory of config and no
  single file, since mise reads an environment's file beside `mise.toml` in a
  directory alone;
- MISE_IGNORED_CONFIG_PATHS and MISE_TASK_DISABLE_PATHS name the checkout, so
  no config and no task file in it is read, and MISE_CEILING_PATHS, so no
  `.miserc.toml` is, which mise reads before either.

The working directory stays the checkout: a task judges the tree it is run in.

A TASK THAT RUNS THE REPOSITORY'S TOOLCHAIN OR ITS CODE is not one of these:
such a check runs what the pull request wrote, whatever config starts it. Its
own file says so (mise_config.TOOLCHAIN), and it is started through the
repository's config, with its pins, its `[env]` and its hooks, as a
repository's own tasks are: by `belt own-config`.

What is written is the canon's, but for a few values:

- `mise.toml`, and a `mise.<env>.toml` for each the repository tracks that
  `mise/include/` has a file for, each including that file by its path in this
  tree; in `mise.toml`, the belt's tasks by their path too, and the settings
  and the template of a cached task that the canon decides for a repository
  (canon_files.SETTINGS, #3598). An environment the repository lacks is
  lacking here as in a clone (#3589), and of its own file the name alone is
  read;
- this tree's own locks, and beside them the dependency trees they name
  (selections.LOCK_TREES, #3618), without which mise installs no `pipx:` tool:
  so the belt's tools, and the packages those install, are the ones of the
  commit the gate pins, and never of a lock the pull request writes;
- the scaffold's `.miserc.toml`, under the name mise reads in a directory of
  config, `miserc.toml`;
- the scaffold's file for Linux (#3462), which fills that template. Two of its
  values are the gate's: where git keeps this checkout's files, which the
  scaffold finds from `config_root`, the home directory for a config that is
  in no repository, and this tree, which a cached task reads the belt from;
- from the repository, the names of its root config's `[env]` that a belt
  command reads, DOCUMENTED, each a plain string: mise renders a template in
  one before any task runs.

yq, which the belt pins, writes the TOML. Exit 0 with one line; 1 where the
repository's config does not decode or a documented name holds no plain
string; 2 on a usage error.
"""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from belt import (
    canon_files,
    commit_scopes,
    decoded,
    findings,
    inputs,
    mise_config,
    own_config,
    pinned,
    selections,
    sql_lint,
    tracked,
    workflow_command,
)
from belt.tree import MISE, ROOT

# The names of a repository's `[env]` that a belt command reads, each where
# scaffold/mise.toml documents it. It is the allowed set: any other name stays
# the repository's own. The fuzz toolchain's readers are
# belt/fuzz_search_rust.py and belt/coverage_measure.py.
DOCUMENTED = (commit_scopes.NAME, sql_lint.INPUT, "FUZZ_TOOLCHAIN")
SCAFFOLD = ROOT / "scaffold"
# The scaffold's file that mise reads before it looks for config, and its name
# in a directory of config.
MISERC = ".miserc.toml"
# The belt's file for the root config; each other is an environment's.
BASE = "base"

type Table = dict[str, object]


def documented() -> Table:
    """Read the names of the repository's `[env]` that a belt command reads.

    Returns:
        Each that its root config sets, and its value; none where it tracks
        no root config.

    Raises:
        decoded.UndecodableError: `env` is no table; the subject is the
            config.
        findings.RefusedError: a value is not a plain string, likewise.

    """
    if not tracked.has(mise_config.ROOT_CONFIG):
        return {}
    config = Path(mise_config.ROOT_CONFIG)
    try:
        table = decoded.as_object(decoded.toml_file(config).get("env", {}), "env")
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject=str(config)) from err
    found = {name: table[name] for name in DOCUMENTED if name in table}
    for name, value in found.items():
        if not isinstance(value, str) or "{" in value:
            raise findings.RefusedError(
                f"[env] {name} is not a plain string",
                ["the gate carries its text to the belt, and renders no template"],
                subject=str(config),
            )
    return found


def configs(env: Table) -> dict[str, Table]:
    """Lay out the root's config, and that of each environment the tree has.

    `env` is what `documented` read of the repository.

    Returns:
        Each by its name.

    """
    decided = decoded.toml_file(SCAFFOLD / canon_files.SETTINGS)
    root: Table = {
        "settings": decided["settings"],
        "task_config": {"includes": [(MISE / "tasks").as_posix()]},
        "task_templates": decided["task_templates"],
        "env": env,
    }
    has = {BASE, *map(mise_config.environment_of, mise_config.tree_configs())}
    return {
        "mise.toml" if file.stem == BASE else f"mise.{file.stem}.toml": {
            "include": [file.as_posix()],
            **(root if file.stem == BASE else {}),
        }
        for file in sorted((MISE / "include").glob("*.toml"))
        if file.stem in has
    }


def platform() -> Table:
    """Read the scaffold's file for Linux, as the gate's cached tasks need it.

    Returns:
        It, with git's own paths stated and this tree among what is read.

    """
    config = decoded.toml_file(SCAFFOLD / mise_config.PLATFORM_CONFIG)
    templates = decoded.as_object(config["task_templates"], "task_templates")
    cached = decoded.as_object(templates["cached"], "cached")
    reads = decoded.as_array(cached["allow_read"], "allow_read")
    ask = ["rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"]
    said = tracked.answer("say where it keeps its files", ask)
    git_dir, common = decoded.lines(decoded.load_text(said))
    names = {
        "git_file": ".git" if Path(".git").is_file() else "",
        "git_dir": git_dir,
        "git_common_dir": common,
    }
    reading = cached | {"allow_read": [*reads, ROOT.as_posix()]}
    return config | {"vars": names, "task_templates": templates | {"cached": reading}}


def write(path: Path, table: Table) -> None:
    """Write one config, as TOML; no yq of the belt's is `pinned.tool`'s refusal.

    Raises:
        findings.RefusedError: yq refused it.

    """
    done = subprocess.run(
        [pinned.tool("yq"), "--input-format=json", "--output-format=toml"],
        input=json.dumps(table).encode(),
        capture_output=True,
    )
    if done.returncode:
        words = decoded.shown_text(done.stderr).strip()
        raise findings.RefusedError(
            f"yq could not write it: {words}", subject=str(path)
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
    checkout = Path.cwd()
    written = configs(documented())
    directory.mkdir(parents=True, exist_ok=True)
    for name, table in written.items():
        write(directory / name, table)
        lock = mise_config.lock_of(name)
        shutil.copyfile(ROOT / lock, directory / lock)
    trees = selections.LOCK_TREES
    shutil.copytree(ROOT / trees, directory / trees, dirs_exist_ok=True)
    write(directory / mise_config.PLATFORM_CONFIG, platform())
    shutil.copyfile(SCAFFOLD / MISERC, directory / MISERC.removeprefix("."))
    held = own_config.held(directory.absolute(), checkout)
    workflow_command.assign(Path(inputs.required("GITHUB_ENV")), held)
    workflow_command.say(
        f"gate-config: mise reads {directory}, and nothing in {checkout}"
    )
    return 0
