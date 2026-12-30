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
import os
import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, gate_cache_key, mise_config, workflow_yaml
from belt.release import caller_pins
from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from tests.support import standins
INCLUDE = repo_support.MISE / "include"
BASE = "base"
# An environment that is the repository's alone: what an extension builds and
# runs on is pinned by the repository, so the belt has no file for it.
OWN = {"pgrx"}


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
    table = mise_config.header(task)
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


def kept_as_built(keys: Iterable[str]) -> list[str]:
    """Name each tool the gate's caches would keep though it is a download.

    An entry holds the directories named for a backend that builds
    (belt/gate_cache_key.py), and mise names a tool's directory for its key:
    `cargo:cargo-fuzz` is in `cargo-cargo-fuzz`, and a tool pinned by its
    registry name alone is in a directory of that name.

    Returns:
        The keys.

    """
    return [
        key
        for key in keys
        for backend in gate_cache_key.BUILT
        if re.sub(r"[^a-z0-9]+", "-", key.lower()).startswith(f"{backend}-")
        and not key.startswith(f"{backend}:")
    ]


def test_no_download_of_the_belts_is_kept_as_a_built_tool() -> None:
    """A prebuilt tool named like a built one's directory is pinned by backend."""
    pins = [
        key for path in INCLUDE.glob("*.toml") for key in mise_config.read(path).tools
    ]
    assert "cargo:cargo-fuzz" in pins
    assert kept_as_built(pins) == []
    planted = ["cargo-nextest", "go-task", "go", "aqua:cargo-bins/cargo-binstall"]
    assert kept_as_built(planted) == ["cargo-nextest", "go-task"]


# mise asked for a tool by name in a step's own shell.
ASKED = re.compile(r"\bmise (?:-C \S+ )?(?:install|which) ([^\n&|)]*)")


def unnamed(where: str, document: dict[str, object]) -> list[str]:
    """Name each belt tool a step asks for by name, its environment unnamed.

    mise reads an environment's file only where the environment is named,
    and a locked install refuses a tool no file it read pins (measured on
    2026.12.20), so such a step fails where it runs, and no gate row runs a
    release's. The canon action takes no names: it installs the belt whole.

    Returns:
        One line per tool.

    """
    pins = {
        spelt: path.stem
        for path in INCLUDE.glob("*.toml")
        for key in mise_config.read(path).tools
        for spelt in (key, caller_pins.tool_name(key))
    }
    runs = document.get("runs")
    holders = [decoded.as_object(runs, "runs")] if runs else []
    if not runs:
        holders = [j for j in workflow_yaml.jobs(document).values() if "steps" in j]
    found: list[str] = []
    for holder in holders:
        for step in workflow_yaml.steps(holder):
            given = decoded.as_object(step.get("with", {}), "with")
            env = {
                name: value
                for each in (document, holder, step)
                for name, value in decoded.as_object(each.get("env", {}), "env").items()
            }
            of = f"{env.get('MISE_ENV', '')},{given.get('mise_env', '')}".split(",")
            asked = ASKED.findall(str(step.get("run", "")))
            words = " ".join([*asked, str(given.get("install_args", ""))])
            found += [
                f"{where}: {step.get('name')}: {word} is {pins[word]}'s"
                for word in words.replace('"', " ").split()
                if pins.get(word, BASE) not in {BASE, *of}
            ]
    return found


def test_a_tool_asked_for_by_name_has_its_environment_named() -> None:
    """Every workflow, and every composite action (#3460)."""
    root = repo_support.CANON / ".github"
    files = [
        *sorted((root / "workflows").glob("*.yml")),
        *sorted((root / "actions").glob("*/action.yml")),
    ]
    assert [
        line
        for path in files
        for line in unnamed(
            path.relative_to(root).as_posix(), workflow_yaml.document(path)
        )
    ] == []


@pytest.mark.parametrize(
    "step",
    [
        {"run": 'mise -C "${ROOT}" install "aqua:sigstore/cosign" jq'},
        {"run": 'cosign=$(mise -C "${ROOT}" which cosign)'},
        {"uses": "jdx/mise-action@x", "with": {"install_args": "aqua:sigstore/cosign"}},
    ],
    ids=["an install", "a lookup", "mise-action's list"],
)
def test_each_way_a_tool_is_asked_for_is_read(step: dict[str, object]) -> None:
    """Red with no environment named, and clean with it."""
    lacking: dict[str, object] = {"runs": {"steps": [{"name": "Planted", **step}]}}
    (line,) = unnamed("planted", lacking)
    assert line.startswith("planted: Planted: ")
    assert line.endswith("cosign is release's")
    has: dict[str, object] = {
        "runs": {"steps": [{**step, "env": {"MISE_ENV": "release"}}]}
    }
    assert unnamed("planted", has) == []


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
        header = f'#MISE mise_env="{envs}"\n' if envs else ""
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
    """The base's tool, and none of the others."""
    assert scratch.installed_by("lint:typos") == {BASE}


@pytest.mark.parametrize(
    ("task", "envs"),
    [
        ("lint:deny", {"rust"}),
        ("lint:go", {"go"}),
        ("lint:notices", {"rust", "go"}),
        ("lint:python", {"python"}),
        ("lint:types", {"typescript"}),
        # A pgrx schema snapshot is known by its name, and cargo is not asked.
        ("lint:sql", {"sql"}),
        ("audit:blast-radius", {"release"}),
        ("lint:reuse", {"pypi"}),
        ("lint:yaml", {"pypi"}),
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


# What `cargo install <crate> --locked --root <directory>` leaves.
CARGO = """#!/bin/sh
while [ "$1" != --root ]; do shift; done
mkdir -p "$2/bin"
echo '#!/bin/sh' > "$2/bin/cargo-fuzz"
chmod +x "$2/bin/cargo-fuzz"
"""
# The real mise, each start of it logged. mise links a shim to the mise on
# PATH, which can be this one, and knows a shim by the path it was started by:
# so the real one is started by a link of the same name.
LOGGED = """#!/bin/bash
echo "${0##*/} $*" >> "${STARTS}"
exec "${REAL}/${0##*/}" "$@"
"""


def test_a_fuzz_lint_finds_its_tool_on_a_clean_store(
    scratch: Scratch, track: support.Track, store: standins.Store
) -> None:
    """Beside a lint that installs a tool of its own, from an empty store (#3611).

    The `fuzz` environment is the belt's own file, whose tool a stand-in cargo
    builds when mise's shim is first started: the belt asks for no install
    (#3623). The lint has the tool first, and next refuses a harness with a
    lockfile of its own, so that refusal says the tool was found.
    """
    belt = scratch.tmp / "belt"
    config = repo_support.delivered(belt=belt)
    # The stand-ins' tools, and the belt's own tasks.
    config = config.replace(f"{belt}/tasks", f"{repo_support.MISE}/tasks")
    (scratch.repo / "mise.toml").write_text(config)
    fuzz = json.dumps(str(INCLUDE / "fuzz.toml"))
    (scratch.repo / "mise.fuzz.toml").write_text(f"include = [{fuzz}]\n")
    (scratch.repo / "fuzz").mkdir()
    for name in ("Cargo.toml", "Cargo.lock"):
        (scratch.repo / "fuzz" / name).touch()
    track(scratch.repo)
    bins = scratch.tmp / "bin"
    store.plant(bins / "cargo", CARGO)
    store.plant(bins / "mise", LOGGED)
    real, starts = scratch.tmp / "real", scratch.tmp / "starts"
    real.mkdir()
    for name in ("mise", "cargo-fuzz"):
        (real / name).symlink_to(support.tool("mise"))
    path = f"{bins}{os.pathsep}{repo_support.path_without('cargo-fuzz')}"
    done = subprocess.run(
        ["mise", "run", "lint:fuzz-build", ":::", "lint:go-tidy"],
        cwd=scratch.repo,
        env=scratch.env | {"PATH": path, "STARTS": str(starts), "REAL": str(real)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    installs = scratch.tmp / "data" / "installs"
    assert (installs / "http-held-go").is_dir(), done.stderr
    assert "lint:fuzz-build: fuzz/Cargo.lock is committed" in done.stderr
    assert list(installs.glob("cargo-cargo-fuzz/*/bin/cargo-fuzz"))
    asked = starts.read_text().splitlines()
    assert "mise which cargo-fuzz" in asked
    assert not [line for line in asked if line.startswith("mise install")]


# A repository that takes the belt: a file for each of the two lints to judge.
JUDGED = {
    "a.yml": "---\na: 1\n...\n",
    "LICENSES/0BSD.txt": "Planted.\n",
    "REUSE.toml": (
        'version = 1\n\n[[annotations]]\npath = "**"\n'
        'SPDX-FileCopyrightText = "2026 Planted"\nSPDX-License-Identifier = "0BSD"\n'
    ),
}
# What the tasks below start beside git and the tools mise installs.
STARTED = ("bash", "mise", "rsync")


@pytest.fixture
def ran(tmp_path: Path, env: support.Env) -> Callable[[str], tuple[int, str]]:
    """Give a row the real mise, running one task in the tree at `repo`.

    Its PATH holds what the task starts and no copy of a belt tool: the
    suite's own PATH holds the belt's, and a runner's image may ship one
    (#3583).

    Returns:
        The runner: a task's name in; its status and all it said out.

    """
    bins = support.git_only(tmp_path / "bin")
    for name in STARTED:
        Path(bins, name).symlink_to(support.tool(name))

    def run(task: str) -> tuple[int, str]:
        done = subprocess.run(
            ["mise", "run", task],
            cwd=tmp_path / "repo",
            env=repo_support.mise_env(tmp_path, env=env, PATH=bins),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return done.returncode, done.stdout + done.stderr

    return run


@pytest.fixture
def judged(tmp_path: Path, track: support.Track) -> Path:
    """Plant a repository that takes the belt and no environment, at `repo`.

    Returns:
        The tree.

    """
    tree = tmp_path / "repo"
    for name, text in JUDGED.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    (tree / "mise.toml").write_text(repo_support.delivered())
    track(tree)
    return tree


@pytest.fixture
def take_pypi(
    judged: Path, plant: repo_support.Plant, track: support.Track
) -> Callable[[], None]:
    """Give a row the step that adds the `pypi` environment to its tree.

    With the file come its lock and the trees that names, as in a repository:
    mise finds a tool installed from a tree by its lock alone (#3618).

    Returns:
        The step.

    """

    def take() -> None:
        locked = ("mise.pypi.lock", ".mise/locks/mise.pypi/")
        names = repo_support.tracked(repo_support.CANON, *locked)
        own = f'include = ["{INCLUDE / "pypi.toml"}"]\n'
        plant(judged, names, {"mise.pypi.toml": own})
        track(judged)

    return take


@pytest.mark.parametrize(
    ("task", "tool"), [("lint:reuse", "reuse"), ("lint:yaml", "yamllint")]
)
def test_a_tree_without_the_pypi_file_is_red_naming_it(
    task: str,
    tool: str,
    take_pypi: Callable[[], None],
    ran: Callable[[str], tuple[int, str]],
) -> None:
    """Mise says nothing of the file a tree lacks, so the lint does (#3589)."""
    status, said = ran(task)
    assert status == 1, said
    lacks = f"{tool} is of the pypi environment, which this tree lacks"
    assert f"{task}: {lacks}\n  {support.lacks('pypi')}\n" in said
    take_pypi()
    status, said = ran(task)
    assert status == 0, said


@pytest.mark.parametrize(
    ("task", "ending"),
    [
        ("lint:biome", "clean across 1 files"),
        ("lint:tsconfig-dials", "no tsconfig.json tracked, skipped"),
        ("lint:types", "no TypeScript tracked, skipped"),
        ("lint:typescript-properties", "no fast-check in a tracked lockfile, skipped"),
    ],
)
def test_a_tree_without_typescript_needs_no_typescript_file(
    task: str,
    ending: str,
    tmp_path: Path,
    track: support.Track,
    ran: Callable[[str], tuple[int, str]],
) -> None:
    """JSON and no project: the lint asks for no tsc, and there is none (#3676)."""
    tree = tmp_path / "repo"
    tree.mkdir()
    (tree / "a.json").write_text('{ "a": 1 }\n')
    (tree / "mise.toml").write_text(repo_support.delivered())
    track(tree)
    status, said = ran(task)
    assert status == 0, said
    assert f"{task}: {ending}\n" in said


# What `mise lock` writes for the belt's reuse in a lock of format 5, as
# monumental-archive-db tracks it at f99c6eb: the lock, and the project uv
# resolved the tool's packages from.
REUSE_TREE = ".mise/locks/mise.pypi/pipx-reuse/6.3.0~068c1fb0"
REUSE_LOCKED = {
    "mise.pypi.lock": f"""\
lockfile_version = 5

[[tools."pipx:reuse"]]
version = "6.3.0"
backend = "pipx:reuse"
specifiers = ["6.3.0"]
uv = {{ path = "{REUSE_TREE}", digest = "sha256:\
a0a24b3ed7d178a19c37d860cd43429adac2d143ed0fa764a15fe53f29f1a3e0" }}

[tools."pipx:reuse".options]
extras = "charset-normalizer"
""",
    f"{REUSE_TREE}/pyproject.toml": """\
[project]
name = "mise-pypi-tool-environment"
version = "0.0.0"
requires-python = ">=3.10"
dependencies = ["reuse[charset-normalizer]==6.3.0"]
""",
}


def test_a_locked_pypi_tool_does_not_make_a_python_repository(
    tmp_path: Path, track: support.Track, ran: Callable[[str], tuple[int, str]]
) -> None:
    """No Python and no mise.python.toml: lint:python skips, ruff unasked (#3605)."""
    tree = tmp_path / "repo"
    files = REUSE_LOCKED | {
        "mise.toml": repo_support.delivered(),
        "mise.pypi.toml": f'include = ["{INCLUDE / "pypi.toml"}"]\n',
    }
    for name, text in files.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    track(tree)
    status, said = ran("lint:python")
    assert status == 0, said
    assert "lint:python: no Python or ruff config tracked, skipped\n" in said
