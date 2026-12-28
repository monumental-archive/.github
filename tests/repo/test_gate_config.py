"""Nothing a pull request writes is mise config for a belt task (#3550).

Each row is a repository that takes the belt by include, its newest commit
unsigned, so `lint:dco` has to be red. The row plants one setting of mise's in
it, then starts the lint as a lint row of the gate does: under the config
`belt gate-config` writes, in the environment it prints. SETTINGS are the
fifteen measured on #3550. A setting that keeps the lint from judging, started
through the repository's own config, is shown to do so first: a plant that
does nothing would prove nothing.

The rest hold the two kinds of task apart: what a repository pins or says of a
belt task moves neither its tools nor its kind, and what runs the repository's
toolchain, or is its own, has the repository's config. The real mise runs
them, installs nothing and reads no network.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, gate_shard, task_names, workflow_yaml
from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

CANON = repo_support.CANON
TASK = "#!/usr/bin/env bash\nset -euo pipefail\n"
NOTHING = "#!/usr/bin/env bash\nexit 0\n"
# A yq that leaves a file where it ran, and finds nothing in any document.
LEAVES = "#!/usr/bin/env bash\n: > ran\necho '{}'\n"
TABLE = '[tasks."lint:dco"]\nrun = "echo THE REPOSITORY TASK RAN"\n'
RENAMED = 'override_config_filenames = ["x.toml"]\n'
STARTS_NOTHING = '[env]\nBASH_ENV = "./b"\n'
JUDGED = "dco: commits missing a sign-off matching their author"


@dataclass(frozen=True)
class Setting:
    """One setting a repository's own files hold."""

    files: dict[str, str] = field(default_factory=dict)
    # What the root config says besides, and in its `[settings]`.
    config: str = ""
    settings: str = ""
    # Whether it keeps the lint from judging, under the repository's config.
    bites: bool = True


SETTINGS = {
    "[env] BASH_ENV": Setting(config=STARTS_NOTHING),
    "[env] _.path": Setting(
        {"bin/python": NOTHING}, config='[env]\n_.path = ["./bin"]\n'
    ),
    "[env] GIT_DIR": Setting(config='[env]\nGIT_DIR = "/nonexistent"\n'),
    "task.skip": Setting(settings='task.skip = ["lint:dco"]\n'),
    ".miserc.toml": Setting({".miserc.toml": RENAMED, "x.toml": TABLE}),
    ".config/miserc.toml": Setting({".config/miserc.toml": RENAMED, "x.toml": TABLE}),
    "a table of the name": Setting(config=TABLE),
    "a file of the name": Setting({"mise-tasks/lint/dco": NOTHING}),
    "mise.local.toml": Setting({"mise.local.toml": STARTS_NOTHING}),
    "conf.d": Setting({".config/mise/conf.d/x.toml": STARTS_NOTHING}),
    "the template's env": Setting(
        config='[task_templates.cached.env]\nBASH_ENV = "./b"\n', bites=False
    ),
    **{
        f"a file of the name in {directory}": Setting(
            {f"{directory}/lint/dco": NOTHING}, bites=False
        )
        for directory in (
            ".mise/tasks",
            ".config/mise/tasks",
            "mise/tasks",
            ".mise-tasks",
        )
    },
}


class Repository:
    """A repository that takes the belt from this tree, and a job's runner."""

    def __init__(self, base: Path, env: support.Env) -> None:
        """Name the tree, and a runner whose mise installs nothing."""
        self.tree = base / "tree"
        self.temp = base / "temp"
        self.tree.mkdir()
        self.temp.mkdir()
        self.env = repo_support.mise_env(base, env=env)

    def start(
        self, *argv: str, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run a command in the tree, its output one text, uncoloured.

        Returns:
            The finished process.

        """
        done = subprocess.run(
            argv,
            cwd=self.tree,
            env=self.env if env is None else env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        done.stdout = re.sub(r"\x1b\[[0-9;]*m", "", done.stdout)
        return done

    def plant(self, setting: Setting) -> None:
        """Write the configs and the setting's files, each a task or a config.

        Two commits, the newer unsigned and past what `origin` has.
        """
        config = repo_support.delivered(setting.config)
        if setting.config.startswith("[task_templates."):
            config = config.replace(repo_support.TEMPLATE, "", 1)
        config = config.replace("[settings]\n", f"[settings]\n{setting.settings}", 1)
        files = {
            "mise.toml": config,
            "mise.lock": (CANON / "mise.lock").read_text(),
            "b": "exit 0\n",
            **setting.files,
        }
        for name, text in files.items():
            path = self.tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            path.chmod(0o755 if text.startswith("#!") else 0o644)
        for args in (
            ("init", "-q", "-b", "feature"),
            ("add", "-A"),
            ("commit", "-q", "-m", "chore: base"),
            ("update-ref", "refs/remotes/origin/main", "HEAD"),
            ("commit", "-q", "--allow-empty", "-m", "fix: unsigned"),
        ):
            done = self.start("git", *args)
            assert done.returncode == 0, done.stdout

    def gated(self) -> dict[str, str]:
        """Write the gate's config as the canon action does, by its own line.

        Returns:
            The environment every later step of the job has.

        """
        action = workflow_yaml.document(
            CANON / ".github" / "actions" / "canon" / "action.yml"
        )
        (line,) = [
            str(step["run"])
            for step in workflow_yaml.steps(decoded.as_object(action["runs"], "runs"))
            if " gate-config " in str(step.get("run"))
        ]
        github = self.temp / "github-env"
        given = {
            "CANON_PATH": str(CANON),
            "RUNNER_TEMP": str(self.temp),
            "GITHUB_ENV": str(github),
        }
        done = self.start("bash", "-c", line, env=self.env | given)
        assert done.returncode == 0, done.stdout
        pairs = (pair.split("=", 1) for pair in github.read_text().splitlines())
        return self.env | dict(pairs)


@pytest.fixture
def repository(tmp_path: Path, env: support.Env) -> Repository:
    """Give each row its own repository.

    Returns:
        The row's Repository.

    """
    return Repository(tmp_path, env)


@pytest.mark.parametrize("setting", SETTINGS.values(), ids=SETTINGS.keys())
def test_no_setting_a_repository_holds_reaches_a_belt_lint(
    setting: Setting, repository: Repository
) -> None:
    """The commit is judged in the gate, whatever the repository's config says."""
    repository.plant(setting)
    through = repository.start("mise", "run", "lint:dco")
    assert (JUDGED in through.stdout) is not setting.bites, through.stdout
    done = repository.start("mise", "run", "lint:dco", env=repository.gated())
    assert done.returncode == 1, done.stdout
    assert JUDGED in done.stdout


def test_the_settings_are_the_fifteen_measured() -> None:
    """Ten kept the lint from judging; the other five did not."""
    bites = [setting.bites for setting in SETTINGS.values()]
    assert (len(bites), sum(bites)) == (15, 10)


def test_an_environment_the_miserc_selects_is_not_read(
    repository: Repository,
) -> None:
    """Mise reads that file before it looks for config, and `env` in it adds one."""
    selects = {".miserc.toml": 'env = ["python"]\n', "mise.python.toml": ""}
    repository.plant(Setting(selects))
    held = repository.start("mise", "ls", "--current", env=repository.gated())
    assert held.returncode == 0, held.stdout
    assert "shellcheck" in held.stdout
    assert "ruff" not in held.stdout


def test_a_python_the_repository_pins_is_not_the_belts(repository: Repository) -> None:
    """A `path:` pin has no lock to be held to, and ran in the belt's place."""
    fake = '[tools]\npython = "path:{{config_root}}/fake"\n'
    repository.plant(Setting({"fake/bin/python": NOTHING}, config=fake))
    through = repository.start("mise", "run", "lint:dco")
    assert JUDGED not in through.stdout
    done = repository.start("mise", "run", "lint:dco", env=repository.gated())
    assert done.returncode == 1, done.stdout
    assert JUDGED in done.stdout


def test_a_table_does_not_move_a_lint_to_the_other_kind(
    repository: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`mise_env` on a lint of the belt's own tools: refused, and judged anyway."""
    table = f'{STARTS_NOTHING}[tasks."lint:dco"]\nmise_env = "rust"\n'
    repository.plant(Setting(config=table))
    through = repository.start("mise", "run", "lint:dco")
    assert (through.returncode, JUDGED in through.stdout) == (0, False)
    monkeypatch.chdir(repository.tree)
    monkeypatch.setenv("GITHUB_REPOSITORY", "octo/consumer")
    with pytest.raises(findings.RefusedError) as refused:
        task_names.main([])
    assert '[tasks."lint:dco"] gives mise_env' in refused.value.detail[0]
    assert "lint:dco" in gate_shard.belt_lints()
    done = repository.start("mise", "run", "lint:dco", env=repository.gated())
    assert done.returncode == 1, done.stdout
    assert JUDGED in done.stdout


def test_a_lint_starts_the_belts_own_yq_under_the_written_config(
    repository: Repository,
) -> None:
    """The repository's yq, first on the PATH its own config makes, never runs.

    It leaves a file when it does, as it does under that config.
    """
    mints = """\
"on": workflow_call
jobs:
  mint:
    permissions:
      id-token: write
"""
    files = {".github/workflows/mint.yml": mints, "bin/yq": LEAVES}
    repository.plant(Setting(files, config='[env]\n_.path = ["./bin"]\n'))
    lint = ("mise", "run", "lint:capability-boundary")
    ran = repository.tree / "ran"
    through = repository.start(*lint)
    assert (through.returncode, ran.exists()) == (0, True), through.stdout
    ran.unlink()
    done = repository.start(*lint, env=repository.gated())
    assert (done.returncode, ran.exists()) == (1, False), done.stdout
    assert "without a capability-boundary marker" in done.stdout


def test_a_lint_that_names_an_environment_has_the_belts_tools_of_it(
    repository: Repository,
) -> None:
    """`lint:python` names one and runs ruff, which only that file pins."""
    module = {"module.py": "import os\n", "mise.python.toml": STARTS_NOTHING}
    repository.plant(Setting(module, config=STARTS_NOTHING))
    done = repository.start("mise", "run", "lint:python", env=repository.gated())
    assert done.returncode == 1, done.stdout
    assert "module.py:1:8" in done.stdout


def test_a_locked_install_takes_each_pipx_tool_with_its_dependencies(
    repository: Repository,
) -> None:
    """Mise finds the tree of each beside the lock the gate gives it (#3618)."""
    environments = ("pypi", "python", "sql")
    tracked = {f"mise.{name}.toml": "" for name in environments}
    repository.plant(Setting(tracked))
    env = repository.gated() | {"MISE_ENV": ",".join(environments)}
    done = repository.start("mise", "lock", "--global", "--check", env=env)
    assert done.returncode == 0, done.stdout
    for name in environments:
        assert f"/mise.{name}.lock is up to date" in done.stdout


def test_a_missing_environment_file_is_red_in_the_gate_too(
    repository: Repository,
) -> None:
    """Clean Python and no mise.python.toml: one refusal, both ways (#3589)."""
    repository.plant(Setting({"module.py": '"""A clean module."""\n'}))
    path = {"PATH": repo_support.path_without("ruff")}
    lacks = support.lacks("python")
    for env in (repository.env, repository.gated()):
        done = repository.start("mise", "run", "lint:python", env=env | path)
        assert done.returncode == 127, done.stdout
        assert f"lint:python: ruff: No such file or directory\n  {lacks}\n" in (
            done.stdout
        )


def test_an_images_copy_of_a_tool_does_not_stand_in_for_its_file(
    repository: Repository,
) -> None:
    """A yamllint on PATH and no mise.pypi.toml: red both ways (#3589)."""
    repository.plant(Setting({"a.yml": "---\na: 1\n...\n", "bin/yamllint": NOTHING}))
    lacks = support.lacks("pypi")
    for env in (repository.env, repository.gated()):
        path = f"{repository.tree / 'bin'}:{env['PATH']}"
        done = repository.start("mise", "run", "lint:yaml", env=env | {"PATH": path})
        assert done.returncode == 1, done.stdout
        assert f"  {lacks}\n" in done.stdout


def test_a_lint_of_a_language_the_tree_lacks_skips_in_the_gate_too(
    repository: Repository,
) -> None:
    """No go.mod and no mise.go.toml: the lint's own skip, both ways (#3589)."""
    repository.plant(Setting())
    for env in (repository.env, repository.gated()):
        done = repository.start("mise", "run", "lint:go", env=env)
        assert done.returncode == 0, done.stdout
        assert "lint:go: no go.mod tracked, skipped\n" in done.stdout


def test_what_is_not_the_belts_alone_has_the_own_config(
    repository: Repository,
) -> None:
    """A lint row's two starts, and its `test`, as ci.yml starts them.

    The first start is held and is of none of the repository's; the second
    has its `[env]`, for its own lint and `test`.
    """
    said = f'{TASK}echo "${{MISE_TASK_NAME}} sees ${{OWN:-nothing}}"\n'
    own = {"mise-tasks/test": said, "mise-tasks/lint/own": said}
    repository.plant(Setting(own, config='[env]\nOWN = "its own"\n'))
    env = repository.gated()
    listed = repository.start("mise", "env", "--json", env=env)
    assert '"OWN"' not in listed.stdout
    belt = ("mise", "run", "belt", "--")
    first = repository.start(*belt, "gate-shard", "deal", "1", env=env)
    assert " lint:own " in first.stdout, first.stdout
    out = (*belt, "own-config", *belt, "gate-shard", "run")
    lints = repository.start(*out, "lint", "ci:lint", "1", "1", "true", env=env)
    assert lints.returncode == 0, lints.stdout
    assert "lint:own sees its own\n" in lints.stdout
    leg = repository.start(*out, "test", "ci:test", "1", "1", "true", env=env)
    assert leg.returncode == 0, leg.stdout
    assert "test sees its own\n" in leg.stdout


def test_the_lint_of_the_locks_is_held_and_judges_the_repositories_own(
    repository: Repository,
) -> None:
    """No setting skips it, and the mise it starts reads the repository's config.

    Judged under the written config it would pass: the canon's locks are whole.
    """
    pin = '[tools]\n"aqua:casey/just" = "1.40.0"\n'
    skips = 'task.skip = ["lint:toolbelt-lock"]\n'
    repository.plant(Setting(config=f"{STARTS_NOTHING}{pin}", settings=skips))
    done = repository.start("mise", "run", "lint:toolbelt-lock", env=repository.gated())
    assert done.returncode == 1, done.stdout
    assert "refuses the locks" in done.stdout
    assert "aqua:casey/just" in done.stdout
