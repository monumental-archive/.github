"""The one reader of tracked mise configs (#3098).

Which definition of a task the gate's plan takes, and how a stanza's
`file` and a task file's name are read as mise reads them. What
lint:task-shell makes of every config's tasks is
tests/unit/test_task_shell.py's.
"""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, mise_config

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support


def test_a_trees_configs_are_its_root_and_each_environments(
    tmp_path: Path, track: support.Track
) -> None:
    """The root first, then by name; none below the root, and none untracked."""
    (tmp_path / "mise.d").mkdir()
    for name in (
        "mise.toml",
        "mise.rust.toml",
        "mise.go.toml",
        "mise.go.lock",
        "mise.d/x.toml",
    ):
        (tmp_path / name).touch()
    track(tmp_path)
    (tmp_path / "mise.local.toml").touch()
    assert mise_config.tree_configs(tmp_path) == [
        "mise.toml",
        "mise.go.toml",
        "mise.rust.toml",
    ]


def test_a_tree_of_environments_alone_has_no_root_config(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The working directory's tree, where no other is named."""
    (tmp_path / "mise.go.toml").touch()
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert mise_config.tree_configs() == ["mise.go.toml"]


def test_a_config_is_locked_beside_it() -> None:
    """Mise's own rule: the config's name, `.lock` for `.toml`."""
    assert mise_config.lock_of("mise.toml") == "mise.lock"
    assert mise_config.lock_of("mise.rust.toml") == "mise.rust.lock"


def test_a_lock_names_its_environment() -> None:
    """None for the root config's, wherever it sits."""
    assert mise_config.environment_of("sub/mise.lock") == ""
    assert mise_config.environment_of("sub/mise.rust.lock") == "rust"


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("mise-tasks/lint/a", "lint:a"),
        ("sub/.mise-tasks/test", "test"),
        ("mise/tasks/ci/_default", "ci"),
        (".config/mise/tasks/fix/x", "fix:x"),
        ("src/lint/a", None),
        ("not-mise-tasks/a", None),
        # `_default` alone names no group.
        ("mise-tasks/_default", None),
        # The task directory is the first one in the path.
        ("mise-tasks/a/mise-tasks/b", "a:mise-tasks:b"),
        # A component only ending in a task directory's name is passed
        # over, and the search goes on along the path (#2465).
        ("x-mise-tasks/a/mise-tasks/b", "b"),
        ("x-mise-tasks/b", None),
    ],
)
def test_a_task_file_is_named_by_its_path(path: str, name: str | None) -> None:
    """`:` for `/` below a task directory; `_default` names the group."""
    assert mise_config.task_name(path) == name


@pytest.mark.parametrize(
    ("config", "root"),
    [
        ("r/mise.toml", "r"),
        ("r/mise/config.toml", "r"),
        ("r/.config/mise/conf.d/belt.toml", "r"),
        ("/r/.mise/config.toml", "/r"),
    ],
)
def test_a_config_resolves_against_the_directory_above_its_own(
    config: str, root: str
) -> None:
    """Out of every `mise/`, `.config/` and `conf.d/` it sits in."""
    assert mise_config.config_root(Path(config)) == Path(root)


@pytest.mark.parametrize(
    ("raw", "given", "resolved"),
    [
        pytest.param("t/a", {}, Path("r/t/a"), id="relative"),
        pytest.param("/abs/a", {}, Path("/abs/a"), id="absolute"),
        pytest.param("{{ env.ORG_X }}/a", {"ORG_X": "/d"}, Path("/d/a"), id="env"),
        pytest.param(
            "{{ env.ORG_UNSET_1872 }}/a",
            {},
            '`file = "{{ env.ORG_UNSET_1872 }}/a"` names a variable this'
            " environment does not set",
            id="unset",
        ),
        pytest.param(
            "{{ vars.x }}/a",
            {},
            '`file = "{{ vars.x }}/a"` carries a template this lint cannot resolve',
            id="other template",
        ),
        pytest.param(
            "{% if x %}a{% endif %}",
            {},
            '`file = "{% if x %}a{% endif %}"` carries a template this lint'
            " cannot resolve",
            id="tag",
        ),
    ],
)
def test_a_file_resolves_as_mise_resolves_it(
    raw: str, given: dict[str, str], resolved: Path | str
) -> None:
    """Its env, then its config's root; a template it cannot read is named."""
    assert mise_config.resolved(raw, Path("r/mise.toml"), given) == resolved


def test_a_belt_may_state_its_env_as_an_array_of_tables() -> None:
    """`[[env]]` names ORG_BELT_DIR as well as `[env]` does."""
    env = [{"A": "1"}, {"ORG_BELT_DIR": "x"}]
    assert mise_config.own_belt(env, Path("r/mise/config.toml")) == {
        "ORG_BELT_DIR": "r/mise"
    }


# One reader decodes a config, and both callers take what it returns
# (#3113): `definitions` for the plan, `config_tasks` for the lint.
def linted(path: Path) -> dict[str, object]:
    """Read a config's tasks as the lint does.

    Returns:
        Each task's definition by name.

    """
    return {t.name: t.definition for t in mise_config.config_tasks(str(path))}


both_callers = pytest.mark.parametrize(
    "caller", [mise_config.definitions, linted], ids=["the plan", "the lint"]
)


@pytest.fixture
def cfg(tmp_path: Path) -> Path:
    """Name the config a row writes.

    Returns:
        Its path.

    """
    return tmp_path / "mise.toml"


@both_callers
@pytest.mark.parametrize(
    ("text", "value"),
    [
        ('"echo hi"', "echo hi"),
        ('["echo hi", "echo ho"]', ["echo hi", "echo ho"]),
        ('[{ task = "y" }, "echo arr"]', [{"task": "y"}, "echo arr"]),
    ],
    ids=["a string", "a list of strings", "a mixed list"],
)
def test_a_short_task_is_its_run(
    cfg: Path, caller: Callable[[Path], object], text: str, value: object
) -> None:
    """A string or a list is the task's `run`, as mise reads it."""
    cfg.write_text(f"[tasks]\nx = {text}\n")
    assert caller(cfg) == {"x": {"run": value}}


@both_callers
@pytest.mark.parametrize("value", ["3", "true"])
def test_a_value_that_is_no_task_is_refused_by_file_and_name(
    cfg: Path, caller: Callable[[Path], object], value: str
) -> None:
    """Mise refuses the whole config on one, so no task in it is read."""
    cfg.write_text(f'[tasks]\na = "echo a"\nx = {value}\n')
    with pytest.raises(decoded.UndecodableError) as refused:
        caller(cfg)
    assert (refused.value.subject, str(refused.value)) == (
        str(cfg),
        "task 'x' is not a task definition",
    )


@both_callers
@pytest.mark.parametrize("value", ["3", "0", "[]"])
def test_tasks_that_is_not_a_table_is_refused_for_both_callers(
    cfg: Path, caller: Callable[[Path], object], value: str
) -> None:
    """An empty or a zero `tasks` is no more a table than `3` is."""
    cfg.write_text(f"tasks = {value}\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        caller(cfg)
    assert (refused.value.subject, str(refused.value)) == (
        str(cfg),
        "tasks is not a table",
    )


@both_callers
def test_a_config_that_is_not_toml_carries_its_file(
    cfg: Path, caller: Callable[[Path], object]
) -> None:
    """The file is the refusal's subject, and the words are the parser's."""
    with pytest.raises(decoded.UndecodableError) as parser:
        decoded.load_toml(b"[tasks")
    cfg.write_text("[tasks")
    with pytest.raises(decoded.UndecodableError) as refused:
        caller(cfg)
    assert (refused.value.subject, str(refused.value)) == (
        str(cfg),
        str(parser.value),
    )


@both_callers
def test_a_config_with_no_tasks_defines_none(
    cfg: Path, caller: Callable[[Path], object]
) -> None:
    """An empty config is a config."""
    cfg.write_text("")
    assert caller(cfg) == {}


# The task table, as the plan reads it.
def test_the_task_table_reads_every_shape_a_config_holds(tmp_path: Path) -> None:
    """A table, a run line, a run list; a config with no `tasks` adds none."""
    (tmp_path / "mise.toml").write_text(
        '[tasks]\nline = "echo a"\nlist = ["echo b", "echo c"]\n'
        '[tasks.table]\nrun = "echo d"\n',
    )
    belt = tmp_path / "belt.toml"
    belt.write_text("")
    got = mise_config.task_table(["mise.toml"], tmp_path, belt)
    assert got == {
        "line": {"run": "echo a"},
        "list": {"run": ["echo b", "echo c"]},
        "table": {"run": "echo d"},
    }


def test_a_task_directory_at_the_root_holds_file_tasks(tmp_path: Path) -> None:
    """Each tracked file there is a task by its path; one below the root is none."""
    files = ["mise-tasks/test/unit", "sub/mise-tasks/test/deep"]
    got = mise_config.task_table(files, tmp_path, tmp_path / "no-belt.toml")
    assert got == {"test:unit": {"file": "mise-tasks/test/unit"}}


def test_a_root_definition_wins(tmp_path: Path) -> None:
    """A root config over a task directory, a task directory over the belt."""
    (tmp_path / "mise.toml").write_text('[tasks."lint:a"]\nrun = "repo"\n')
    belt = tmp_path / "belt.toml"
    belt.write_text(
        '[tasks."lint:a"]\nrun = "belt"\n[tasks."lint:b"]\nrun = "belt"\n'
        '[tasks."lint:c"]\nrun = "belt"\n'
    )
    files = ["mise.toml", "mise-tasks/lint_a", "mise-tasks/lint_b"]
    got = mise_config.task_table(files, tmp_path, belt)
    assert got == {
        "lint:a": {"run": "repo"},
        "lint_a": {"file": "mise-tasks/lint_a"},
        "lint_b": {"file": "mise-tasks/lint_b"},
        "lint:b": {"run": "belt"},
        "lint:c": {"run": "belt"},
    }


def test_a_config_wins_over_a_task_file(tmp_path: Path) -> None:
    """One task in mise.toml and as a file in mise-tasks/: the config's."""
    (tmp_path / "mise.toml").write_text('[tasks."test:a"]\nrun = "config"\n')
    files = ["mise-tasks/test/a", "mise.toml"]
    got = mise_config.task_table(files, tmp_path, tmp_path / "no-belt.toml")
    assert got == {"test:a": {"run": "config"}}


def test_a_task_file_wins_over_the_belt(tmp_path: Path) -> None:
    """One task in mise-tasks/ and in the belt: the repository's."""
    belt = tmp_path / "belt.toml"
    belt.write_text('[tasks."test:a"]\nrun = "belt"\n')
    got = mise_config.task_table(["mise-tasks/test/a"], tmp_path, belt)
    assert got == {"test:a": {"file": "mise-tasks/test/a"}}


@pytest.mark.parametrize(
    "config",
    [
        ".mise.toml",
        "mise/config.toml",
        "mise/conf.d/x.toml",
        ".mise/config.toml",
        ".mise/conf.d/x.toml",
        ".config/mise.toml",
        ".config/mise/config.toml",
        ".config/mise/conf.d/x.toml",
    ],
)
def test_the_plan_reads_no_other_config(tmp_path: Path, config: str) -> None:
    """A task defined only there is not in the plan's table (#3098)."""
    path = tmp_path / config
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[tasks."test:x"]\nrun = "x"\n')
    got = mise_config.task_table([config], tmp_path, tmp_path / "no-belt.toml")
    assert got == {}


def test_an_untracked_root_config_is_not_read(tmp_path: Path) -> None:
    """The plan reads tracked files: one merely there defines nothing."""
    (tmp_path / "mise.toml").write_text('[tasks."test:x"]\nrun = "x"\n')
    got = mise_config.task_table([], tmp_path, tmp_path / "no-belt.toml")
    assert got == {}


def test_a_task_directory_the_plan_does_not_read(tmp_path: Path) -> None:
    """Mise's other task directories, and a `_default` alone, give no task."""
    files = [".mise-tasks/a", "mise/tasks/b", "mise-tasks/_default"]
    got = mise_config.task_table(files, tmp_path, tmp_path / "no-belt.toml")
    assert got == {}


def test_every_declared_task_is_read_with_the_file_it_runs(tmp_path: Path) -> None:
    """A stanza's file, one that is gone, none, and a file no stanza names."""
    held = tmp_path / "mise-tasks" / "a"
    alone = tmp_path / "mise-tasks" / "b"
    held.parent.mkdir()
    for path in (held, alone):
        path.write_text("true\n")
    config = tmp_path / "mise.toml"
    config.write_text(
        '[tasks.a]\nfile = "mise-tasks/a"\n[tasks.gone]\nfile = "x"\n'
        '[tasks.none]\ndepends = ["a"]\n'
    )
    files = [str(config), str(held), str(alone)]
    named = {"file": "mise-tasks/a"}
    assert mise_config.task_files(files) == (
        [
            (str(config), "a", named, held),
            (str(config), "gone", {"file": "x"}, f"{tmp_path / 'x'} is not a file"),
            (str(config), "none", {"depends": ["a"]}, None),
            (str(alone), "b", {"file": str(alone)}, alone),
        ],
        [],
    )
