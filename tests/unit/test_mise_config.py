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
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable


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


def test_what_mise_reads_by_the_system_is_no_environment(
    tmp_path: Path, track: support.Track
) -> None:
    """The environments a tree's configs name are the ones a task may ask for.

    One named in `MISE_ENV` is read on every system, and mise.linux.toml
    asks a shell what no other has to answer (#3462).
    """
    for name in ("mise.linux.toml", "mise.rust.toml"):
        (tmp_path / name).touch()
    track(tmp_path)
    configs = mise_config.tree_configs(tmp_path)
    assert [mise_config.environment_of(config) for config in configs] == ["rust"]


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


def test_a_config_and_its_lock_name_their_environment() -> None:
    """None for the root's, wherever it sits."""
    assert mise_config.environment_of("sub/mise.lock") == ""
    assert mise_config.environment_of("sub/mise.rust.lock") == "rust"
    assert mise_config.environment_of("mise.rust.toml") == "rust"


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


@pytest.mark.parametrize("raw", ["{{ vars.x }}/a", "{% if x %}a{% endif %}"])
def test_a_file_that_carries_a_template_is_named(raw: str) -> None:
    """The lint resolves no template, so it says which it could not."""
    assert mise_config.file_of({"file": raw}, Path("r/mise.toml")) == (
        f'`file = "{raw}"` carries a template this lint cannot resolve'
    )


def test_an_absolute_file_stands_as_itself(tmp_path: Path) -> None:
    """Whatever directory its config is in."""
    held = tmp_path / "a"
    held.touch()
    assert mise_config.file_of({"file": str(held)}, Path("r/mise.toml")) == held


# One reader decodes a config, and both callers take what it returns
# (#3113): `planned` for the plan, `config_tasks` for the lint.
def linted(path: Path) -> dict[str, object]:
    """Read a config's tasks as the lint does.

    Returns:
        Each task's definition by name.

    """
    return {t.name: t.definition for t in mise_config.config_tasks(str(path))}


def planned(path: Path) -> dict[str, object]:
    """Read a config's tasks as the plan does.

    Returns:
        Each task's definition by name.

    """
    return dict(mise_config.read(path).tasks)


both_callers = pytest.mark.parametrize(
    "caller", [planned, linted], ids=["the plan", "the lint"]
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
@pytest.fixture
def belt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Plant the belt's own tree, with no task in it.

    Returns:
        Its `mise/tasks`.

    """
    root = tmp_path / "belt"
    tasks = root / "mise" / "tasks"
    tasks.mkdir(parents=True)
    monkeypatch.setattr(mise_config, "ROOT", root)
    monkeypatch.setattr(mise_config, "MISE", root / "mise")
    return tasks


def task(path: Path, *header: str) -> None:
    """Write a task file with `#MISE` lines."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["#!/usr/bin/env bash", *(f"#MISE {line}" for line in header), "true", ""]
    path.write_text("\n".join(lines))


@pytest.mark.usefixtures("belt")
def test_the_task_table_reads_every_shape_a_config_holds(tmp_path: Path) -> None:
    """A table, a run line, a run list; a belt with no task adds none."""
    (tmp_path / "mise.toml").write_text(
        '[tasks]\nline = "echo a"\nlist = ["echo b", "echo c"]\n'
        '[tasks.table]\nrun = "echo d"\n',
    )
    got = mise_config.task_table(["mise.toml"], tmp_path)
    assert got == {
        "line": {"run": "echo a"},
        "list": {"run": ["echo b", "echo c"]},
        "table": {"run": "echo d"},
    }


@pytest.mark.usefixtures("belt")
def test_a_task_directory_at_the_root_holds_file_tasks(tmp_path: Path) -> None:
    """Each tracked file there is a task by its path; one below the root is none."""
    task(tmp_path / "mise-tasks" / "test" / "unit", 'depends=["build"]')
    files = ["mise-tasks/test/unit", "sub/mise-tasks/test/deep"]
    assert mise_config.task_table(files, tmp_path) == {
        "test:unit": {"depends": ["build"], "file": "mise-tasks/test/unit"}
    }


def test_a_root_definition_wins(tmp_path: Path, belt: Path) -> None:
    """A root config over a task directory, a task directory over the belt."""
    (tmp_path / "mise.toml").write_text('[tasks."lint:a"]\nrun = "repo"\n')
    for name in ("a", "b", "c"):
        task(belt / "lint" / name, 'description="belt"')
        task(tmp_path / "mise-tasks" / "lint" / name, 'description="repo"')
    files = ["mise.toml", "mise-tasks/lint/a", "mise-tasks/lint/b"]
    assert mise_config.task_table(files, tmp_path) == {
        "lint:a": {"run": "repo"},
        "lint:b": {"description": "repo", "file": "mise-tasks/lint/b"},
        "lint:c": {"description": "belt", "file": "mise/tasks/lint/c"},
    }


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
@pytest.mark.usefixtures("belt")
def test_the_plan_reads_no_other_config(tmp_path: Path, config: str) -> None:
    """A task defined only there is not in the plan's table (#3098)."""
    path = tmp_path / config
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[tasks."test:x"]\nrun = "x"\n')
    assert mise_config.task_table([config], tmp_path) == {}


@pytest.mark.usefixtures("belt")
def test_an_untracked_root_config_is_not_read(tmp_path: Path) -> None:
    """The plan reads tracked files: one merely there defines nothing."""
    (tmp_path / "mise.toml").write_text('[tasks."test:x"]\nrun = "x"\n')
    assert mise_config.task_table([], tmp_path) == {}


@pytest.mark.usefixtures("belt")
def test_a_task_directory_the_plan_does_not_read(tmp_path: Path) -> None:
    """Mise's other task directories, and a `_default` alone, give no task."""
    files = [".mise-tasks/a", "mise/tasks/b", "mise-tasks/_default"]
    task(tmp_path / "mise-tasks" / "_default")
    assert mise_config.task_table(files, tmp_path) == {}


def test_every_declared_task_is_read_with_the_file_it_runs(tmp_path: Path) -> None:
    """A stanza's file, one that is gone, none, and a file no stanza names."""
    held = tmp_path / "mise-tasks" / "a"
    alone = tmp_path / "mise-tasks" / "b"
    held.parent.mkdir()
    held.write_text("true\n")
    task(alone, "hide=true")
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
            (str(alone), "b", {"hide": True, "file": str(alone)}, alone),
        ],
        [],
    )


# A task file's header, the TOML of its `#MISE` lines (#3459).
def test_a_header_is_read_as_mise_reads_it(tmp_path: Path) -> None:
    """Each spelling of the word, and a value over several lines."""
    path = tmp_path / "a"
    path.write_text(
        "#!/usr/bin/env bash\n"
        '#MISE description="one"\n# MISE hide=true\n# [MISE] quiet=true\n'
        '#MISE depends=[\n#MISE   "x",\n#MISE ]\n'
        "# A comment that names MISE_TASK_DIR.\n#MISER no=1\ntrue\n"
    )
    assert mise_config.header(path) == {
        "description": "one",
        "hide": True,
        "quiet": True,
        "depends": ["x"],
    }


@pytest.mark.parametrize("inside", ["\x85", "\u2028"])
def test_a_header_line_ends_at_a_newline_alone(inside: str, tmp_path: Path) -> None:
    """As mise reads it: the character is the description's (#3566)."""
    path = tmp_path / "a"
    task(path, f'description="a{inside}b"', "hide=true")
    assert mise_config.header(path) == {"description": f"a{inside}b", "hide": True}


# What a config pins, with what it includes (#3459).
CANON = "octo/canon"
AT = f"git::https://github.com/{CANON}.git//mise"


def test_a_config_pins_its_own_tools_over_the_included_ones(
    tmp_path: Path, belt: Path
) -> None:
    """The belt's file from the belt's tree, a local one from the config's."""
    included = belt.parent / "include"
    included.mkdir()
    (included / "base.toml").write_text('[tools]\na = "belt"\nb = "belt"\n')
    (tmp_path / "own.toml").write_text('[tools]\nb = "local"\nc = "local"\n')
    config = tmp_path / "mise.toml"
    config.write_text(
        f'include = ["{AT}/include/base.toml?ref=1", "own.toml"]\n[tools]\nc = "root"\n'
    )
    assert mise_config.tools(config) == {"a": "belt", "b": "local", "c": "root"}


def test_an_include_that_is_not_the_belts_is_refused(cfg: Path) -> None:
    """Nothing here fetches, so its tools could not be read."""
    entry = "git::https://github.com/octo/other.git//mise.toml?ref=1"
    cfg.write_text(f'include = ["{entry}"]\n')
    with pytest.raises(decoded.UndecodableError) as refused:
        mise_config.tools(cfg)
    assert (refused.value.subject, str(refused.value)) == (
        str(cfg),
        f"includes {entry}, which is no file of the belt's",
    )


def test_the_belt_pins_every_file_of_its_includes(tmp_path: Path) -> None:
    """Whichever of them a tree includes."""
    (tmp_path / "include").mkdir()
    for name in ("base", "rust"):
        (tmp_path / "include" / f"{name}.toml").write_text(f'[tools]\n{name} = "1"\n')
    assert mise_config.belt_tools(tmp_path) == {"base": "1", "rust": "1"}


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("include = 1\n", "include is not a list"),
        ("include = [1]\n", "an entry of include is not a string"),
        ("env = 1\n", "env is not an object"),
        ("tools = 1\n", "tools is not an object"),
        ("task_config = 1\n", "task_config is not an object"),
        ("[task_config]\nincludes = 1\n", "includes is not a list"),
    ],
)
def test_a_key_of_another_shape_is_refused_by_file(
    cfg: Path, text: str, said: str
) -> None:
    """The config is the refusal's subject."""
    cfg.write_text(text)
    with pytest.raises(decoded.UndecodableError) as refused:
        mise_config.read(cfg)
    assert (refused.value.subject, str(refused.value)) == (str(cfg), said)


def test_an_include_that_is_not_there_is_refused_by_its_path(cfg: Path) -> None:
    """In the system's words, as mise refuses the whole config."""
    cfg.write_text('include = ["gone.toml"]\n')
    gone = cfg.with_name("gone.toml")
    with pytest.raises(decoded.UndecodableError) as refused:
        mise_config.tools(cfg)
    assert (refused.value.subject, str(refused.value)) == (
        str(gone),
        f"[Errno 2] No such file or directory: '{gone}'",
    )


def test_an_include_no_path_can_hold_is_refused_by_the_config(cfg: Path) -> None:
    """A NUL, which TOML can spell."""
    cfg.write_text('include = ["a\\u0000b"]\n')
    with pytest.raises(decoded.UndecodableError) as refused:
        mise_config.included(cfg)
    assert (refused.value.subject, str(refused.value)) == (
        str(cfg),
        "an entry of include is not a path",
    )


def test_a_file_no_path_can_hold_is_named(cfg: Path) -> None:
    """As every other `file` that names none is."""
    assert mise_config.file_of({"file": "a\0b"}, cfg) == (
        '`file = "a\0b"` is not a path'
    )


def test_a_header_that_is_not_toml_carries_its_file(tmp_path: Path) -> None:
    """The task file is the refusal's subject, and the words are the parser's."""
    with pytest.raises(decoded.UndecodableError) as parser:
        decoded.load_toml(b"hide=")
    path = tmp_path / "a"
    path.write_text("#!/usr/bin/env bash\n#MISE hide=\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        mise_config.header(path)
    assert (refused.value.subject, str(refused.value)) == (
        str(path),
        str(parser.value),
    )


def test_what_a_config_takes_from_a_remote(cfg: Path) -> None:
    """Tools and tasks alike, the canon's by path and commit, no local one."""
    cfg.write_text(
        f'include = ["{AT}/include/base.toml?ref=abc", "own.toml"]\n'
        "[task_config]\nincludes = [\n"
        f'  "{AT}/tasks", "mise-tasks",\n'
        '  "git::https://github.com/octo/other.git//mise/tasks?ref=abc",\n]\n'
    )
    other = "git::https://github.com/octo/other.git//mise/tasks?ref=abc"
    assert mise_config.remote_entries(cfg, CANON) == [
        (f"{AT}/include/base.toml?ref=abc", "mise/include/base.toml", "abc"),
        (f"{AT}/tasks", "mise/tasks", ""),
        (other, "", ""),
    ]


def test_a_tasks_own_file_says_which_kind_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The whole line, wherever it stands; naming an environment is not it (#3550)."""
    line = "# gate: repository-toolchain\n"
    files = {
        "lint/marked": f'#MISE mise_env="rust"\n{line}',
        "test/late/_default": f"set -euo pipefail\n{line}",
        "lint/environment": '#MISE mise_env="rust"\n',
        "lint/prose": f"# A task with `{line.strip()}` is another.\n",
        "lint/longer": f"{line.strip()}s\n",
    }
    for name, text in files.items():
        path = tmp_path / "mise" / "tasks" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/usr/bin/env bash\n{text}")
    monkeypatch.setattr(mise_config, "ROOT", tmp_path)
    monkeypatch.setattr(mise_config, "MISE", tmp_path / "mise")
    assert mise_config.toolchain_tasks() == {"lint:marked", "test:late"}


def test_a_test_task_says_in_its_file_that_it_runs_its_platforms_build(
    tmp_path: Path,
) -> None:
    """The whole line, in a tracked file of the root's task directory (#4014)."""
    line = "# gate: platform-build\n"
    files = {
        "mise-tasks/test/marked": line,
        "mise-tasks/test/late/_default": f"set -euo pipefail\n{line}",
        "mise-tasks/test/plain": "",
        "mise-tasks/test/toolchain": "# gate: repository-toolchain\n",
        "mise-tasks/test/longer": f"{line.strip()}s\n",
        "mise/tasks/test/elsewhere": line,
        "mise-tasks/test/untracked": line,
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/usr/bin/env bash\n{text}")
    listed = [name for name in files if not name.endswith("untracked")]
    found = mise_config.platform_build_tasks(listed, tmp_path)
    assert found == {"test:marked", "test:late"}


@pytest.fixture
def standing(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str, list[str]], None]:
    """Give a row a tree to stand in, with a task running there.

    Returns:
        The stander: the task's name and the files the tree tracks, in.

    """

    def stand(task: str, files: list[str]) -> None:
        for name in files:
            (tmp_path / name).touch()
        track(tmp_path)
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("MISE_TASK_NAME", task)

    return stand


@pytest.mark.parametrize(
    ("task", "tracked", "lacking"),
    [
        pytest.param("lint:python", [], ["python"], id="the file is not there"),
        pytest.param("lint:python", ["mise.python.toml"], [], id="it is"),
        pytest.param("lint:fuzz-build", [], ["rust", "fuzz"], id="two"),
        pytest.param("lint:fuzz-build", ["mise.rust.toml"], ["fuzz"], id="one of two"),
        pytest.param("lint:typos", [], [], id="the task names none"),
        pytest.param("test:unit", [], [], id="no task of the belt's"),
        pytest.param("", [], [], id="no task"),
    ],
)
def test_a_running_task_names_the_environment_files_the_tree_lacks(
    task: str,
    tracked: list[str],
    lacking: list[str],
    standing: Callable[[str, list[str]], None],
) -> None:
    """`untracked`'s line for each, in the header's order (#3589)."""
    standing(task, tracked)
    assert mise_config.lacking() == [support.lacks(each) for each in lacking]


def test_an_environment_with_no_file_names_it_and_how_to_add_it(
    standing: Callable[[str, list[str]], None],
) -> None:
    """The file, its writer and its lock, in order; nothing for one tracked."""
    standing("", ["mise.rust.toml"])
    said = (
        "the tree tracks no mise.go.toml, which holds the go tools: `git add`"
        " an empty one, run `mise run fix:canon-files`, then"
        " `MISE_LOCKED=0 mise run belt -- lock-follow`"
    )
    assert mise_config.untracked("go") == [said]
    assert mise_config.untracked("rust") == []


def test_with_no_task_running_no_file_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    """A step of a workflow's starts a belt command under no task."""
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    assert mise_config.lacking() == []
