"""Nothing a pull request writes is mise config for a belt task (#3550).

Each row is a repository that takes the belt by include, its newest commit
unsigned, so `lint:dco` has to be red. The row plants one setting of mise's in
it, then starts the lint as every job of the gate does: under the config
`belt gate-config` writes, in the environment it prints. SETTINGS are the
fifteen measured on #3550. A setting that keeps the lint from judging, started
through the repository's own config, is shown to do so first: a plant that
does nothing would prove nothing.

The rest hold what the written config is for: a pin with no entry in the
copied lock is refused, and the repository's own tasks run under its own.
The real mise runs them, installs nothing and reads no network.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest

from belt import decoded, gate_shard, mise_tasks, workflow_yaml
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

CANON = repo_support.CANON
TASK = "#!/usr/bin/env bash\nset -euo pipefail\n"
NOTHING = "#!/usr/bin/env bash\nexit 0\n"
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
    selects = Setting({
        ".miserc.toml": 'env = ["rust"]\n',
        "mise.rust.toml": '[env]\nFUZZ_TOOLCHAIN = "selected"\n',
    })
    repository.plant(selects)
    assert '"selected"' in repository.start("mise", "env", "--json").stdout
    held = repository.start("mise", "env", "--json", env=repository.gated())
    assert held.returncode == 0, held.stdout
    assert "FUZZ_TOOLCHAIN" not in held.stdout


def test_a_pin_with_no_entry_in_the_copied_lock_is_refused(
    repository: Repository,
) -> None:
    """The lock beside an environment's file is the one enforced (#3459)."""
    pin = '[tools]\n"aqua:casey/just" = "1.40.0"\n'
    repository.plant(Setting({"mise.rust.toml": pin, "mise.rust.lock": ""}))
    env = repository.gated() | {"MISE_ENV": "rust"}
    done = repository.start("mise", "install", "aqua:casey/just", env=env)
    assert done.returncode != 0
    assert "aqua:casey/just@1.40.0 is not in the lockfile" in done.stdout


def test_a_repository_runs_its_own_tasks_under_its_own_config(
    repository: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`test` and `lint:own` see a name the belt does not document; the belt none.

    The test leg's one row starts `test`, and `own_lints` names the lint from
    what mise lists.
    """
    said = f'{TASK}echo "${{MISE_TASK_NAME}} sees ${{OWN:-nothing}}"\n'
    config = Setting(
        {"mise-tasks/test": said, "mise-tasks/lint/own": said},
        config='[env]\nOWN = "its own"\n',
    )
    repository.plant(config)
    env = repository.gated()
    row = ("mise", "run", "belt", "--", "gate-shard", "run", "test", "ci:test")
    leg = repository.start(*row, "1", "1", "true", env=env)
    assert leg.returncode == 0, leg.stdout
    assert "test sees its own\n" in leg.stdout
    monkeypatch.chdir(repository.tree)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert gate_shard.own_lints(gate_shard.lint_tasks()) == {"lint:own"}
    lint = repository.start("mise", "run", "lint:own", env=mise_tasks.own(env))
    assert lint.returncode == 0, lint.stdout
    assert "lint:own sees its own\n" in lint.stdout
    listed = repository.start("mise", "env", "--json", env=env)
    assert '"OWN"' not in listed.stdout
    absent = repository.start("mise", "run", "lint:own", env=env)
    assert absent.returncode != 0
    assert "sees" not in absent.stdout
