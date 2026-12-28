"""The belt's tools, cut by the kind of work that starts them (#3460).

Each file of mise/include/ is one environment: `base.toml`, which every
task runs on, and one file for each kind of work. A task names its
environment in its own file's header, `#MISE mise_env="<name>"`, or names
none. mise installs what a task's environments hold when the task runs, so
nothing predicts a job's tools.

The last rows run the real mise on a scratch repository that takes the
belt as every repository does: an `include` line a file, and the tasks from
an included directory. A task there is the belt's own header over a body
that does nothing, and an environment is one stand-in tool, installed from
a file on disk, so what was installed says which environments mise read and
no row needs the network.
"""

from __future__ import annotations

import collections
import json
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import decoded
from belt.release import caller_pins
from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

INCLUDE = repo_support.MISE / "include"
TASKS = repo_support.MISE / "tasks"
BASE = "base"
# An environment that is the repository's alone: what an extension builds and
# runs on is pinned by the repository, so the belt has no file for it.
OWN = {"pgrx"}
HEADER = "#MISE "


def environments() -> set[str]:
    """Name every environment the belt has, the base aside.

    Returns:
        The names.

    """
    return {path.stem for path in INCLUDE.glob("*.toml")} - {BASE}


def named(task: Path) -> list[str]:
    """Read the environments a task file's header names.

    Returns:
        The names; none for a task of the base.

    """
    headers = [
        line.removeprefix(HEADER)
        for line in decoded.text_file(task).splitlines()
        if line.startswith(HEADER)
    ]
    table = decoded.load_toml("\n".join(headers).encode())
    value = decoded.as_str(table.get("mise_env", ""), f"{task}'s mise_env")
    return value.split(",") if value else []


def task_files() -> dict[str, Path]:
    """Find every belt task file.

    Returns:
        Each file by its path below mise/tasks.

    """
    names = repo_support.tracked(repo_support.CANON, "mise/tasks")
    return {
        name.removeprefix("mise/tasks/"): repo_support.CANON / name for name in names
    }


def test_every_belt_tool_is_in_exactly_one_environment_file() -> None:
    """By the tool, under any backend: a second pin is a second version."""
    held = collections.defaultdict(list)
    for path in sorted(INCLUDE.glob("*.toml")):
        table = decoded.load_toml(path.read_bytes())
        for key in decoded.as_object(table["tools"], f"{path.name}'s [tools]"):
            held[caller_pins.tool_name(key)].append(path.stem)
    assert {tool: files for tool, files in held.items() if len(files) != 1} == {}
    assert BASE in {files[0] for files in held.values()}


def test_every_belt_task_names_an_environment_that_exists_or_none() -> None:
    """Mise runs a task that names an unknown one on the base, and says nothing."""
    asked = {name: named(path) for name, path in task_files().items()}
    known = environments() | OWN
    unknown = {name: envs for name, envs in asked.items() if not known.issuperset(envs)}
    assert unknown == {}
    assert known == {env for envs in asked.values() for env in envs}


class Scratch:
    """A repository that includes a belt of stand-in tools, and a cold mise."""

    def __init__(self, tmp: Path, env: support.Env) -> None:
        """Plant the belt, one tool an environment, and the lines that take it."""
        self.tmp = tmp
        self.env = env(
            tmp / "home",
            MISE_CONFIG_DIR=str(tmp / "config"),
            MISE_DATA_DIR=str(tmp / "data"),
            MISE_CACHE_DIR=str(tmp / "cache"),
            MISE_STATE_DIR=str(tmp / "state"),
            MISE_TRUSTED_CONFIG_PATHS=str(tmp),
            MISE_OFFLINE="1",
            MISE_YES="1",
        )
        self.repo = tmp / "repo"
        self.repo.mkdir()
        include = tmp / "belt" / "include"
        include.mkdir(parents=True)
        for name in (BASE, *sorted(environments())):
            tool = tmp / f"held-{name}"
            tool.write_text("#!/bin/sh\n")
            pin = {"version": "1.0.0", "url": tool.as_uri()}
            fields = ", ".join(f"{key} = {json.dumps(pin[key])}" for key in pin)
            (include / f"{name}.toml").write_text(
                f'[tools]\n"http:held-{name}" = {{ {fields} }}\n'
            )
            line = f"include = [{json.dumps(str(include / f'{name}.toml'))}]\n"
            own = "mise.toml" if name == BASE else f"mise.{name}.toml"
            (self.repo / own).write_text(line)
        with (self.repo / "mise.toml").open("a") as config:
            config.write(
                f"[task_config]\nincludes = [{json.dumps(str(tmp / 'tasks'))}]\n"
            )

    def installed_by(self, task: str) -> set[str]:
        """Run one belt task's header, and see what mise installed for it.

        Returns:
            The environments whose tool is installed.

        """
        path = task.replace(":", "/")
        file = self.tmp / "tasks" / path
        file.parent.mkdir(parents=True)
        envs = ",".join(named(repo_support.task_file(task)))
        header = f'{HEADER}mise_env="{envs}"\n' if envs else ""
        file.write_text(f"#!/usr/bin/env bash\n{header}:\n")
        file.chmod(0o755)
        subprocess.run(
            [support.tool("mise"), "run", task],
            cwd=self.repo,
            env=self.env,
            check=True,
            timeout=60,
        )
        installs = self.tmp / "data" / "installs"
        return {
            held.name.removeprefix("http-held-")
            for held in installs.glob("http-held-*")
        }


@pytest.fixture
def scratch(tmp_path: Path, env: support.Env) -> Scratch:
    """Give each row a repository and a mise that has installed nothing.

    Returns:
        The row's Scratch.

    """
    return Scratch(tmp_path, env)


def test_a_base_task_installs_no_tool_of_another_environment(scratch: Scratch) -> None:
    """The base's tool, and none of the seven others."""
    assert scratch.installed_by("lint:typos") == {BASE}


@pytest.mark.parametrize(
    ("task", "envs"),
    [
        ("lint:deny", {"rust"}),
        ("lint:go", {"go"}),
        ("lint:python", {"python"}),
        ("lint:types", {"typescript"}),
        # A pgrx schema snapshot is SQL, found through cargo.
        ("lint:sql", {"sql", "rust"}),
        ("audit:blast-radius", {"release"}),
        ("lint:fuzz-build", {"rust", "fuzz"}),
        # The belt holds nothing of `pgrx`, and mise asks for no file.
        ("test:pgrx", {"rust"}),
        ("test:pgrx:major", {"rust"}),
    ],
)
def test_a_task_installs_its_own_environments_tools(
    task: str, envs: set[str], scratch: Scratch
) -> None:
    """The base's tool and its own environments', and nothing else."""
    assert scratch.installed_by(task) == {BASE, *envs}
