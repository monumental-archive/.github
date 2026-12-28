"""Table tests for `belt gate-config`, the config a belt task runs under (#3550).

Each row is a repository with tracked mise configs, and what the command
writes for it, read back as TOML: what is carried of each table, what is
not, and what the canon states itself. The rows that start a real mise under
what is written are tests/repo/test_gate_config.py's.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, gate_config, launcher, mise_config
from belt.tree import MISE, ROOT

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

# What `mise.toml` states beside the repository's tables, whatever they are.
STATED = {"include", "settings", "task_config", "task_templates"}


class Written:
    """A tracked repository, and what the command wrote for it."""

    def __init__(self, base: Path, track: support.Track) -> None:
        """Make the empty tree, and name where the row writes."""
        self.tree = base / "tree"
        self.tree.mkdir()
        self.directory = base / "made" / "gate-config"
        self.track = track
        self.job = base / "github-env"

    def run(self, files: dict[str, str]) -> int:
        """Track the files, and write their config.

        Returns:
            The command's status.

        """
        for name, text in files.items():
            (self.tree / name).write_text(text)
        self.track(self.tree)
        return launcher.ended(lambda: gate_config.main([str(self.directory)]))

    def read(self, name: str) -> dict[str, object]:
        """Read one written config.

        Returns:
            It, decoded.

        """
        return decoded.toml_file(self.directory / name)

    def names(self) -> set[str]:
        """List what was written.

        Returns:
            The file names.

        """
        return {path.name for path in self.directory.iterdir()}


@pytest.fixture
def written(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> Written:
    """Give a row its repository, and run it there.

    Returns:
        The row's Written.

    """
    made = Written(tmp_path, track)
    monkeypatch.setenv("GITHUB_ENV", str(made.job))
    monkeypatch.chdir(made.tree)
    return made


def test_the_tools_are_carried_as_they_are_written(written: Written) -> None:
    """A version, a list of them, a table of options, and a quoted key."""
    tools = (
        "[tools]\n"
        'jq = "1.8.2"\n'
        '"aqua:theseus-rs/postgresql-binaries" = ["18.1.0", "17.2.0"]\n'
        'node = { version = "24.1.0", lazy = true, os = ["linux", "macos"] }\n'
        '[[tools.rust]]\nversion = "1.90.0"\n'
        '[[tools.rust]]\nversion = "nightly-2026-07-20"\n'
    )
    assert written.run({"mise.toml": tools}) == 0
    assert (
        written.read("mise.toml")["tools"] == decoded.load_toml(tools.encode())["tools"]
    )


def test_a_documented_name_is_carried_and_another_is_not(written: Written) -> None:
    """The three a belt command reads, and none of what mise acts on."""
    config = (
        "[env]\n"
        'ORG_COMMIT_SCOPES = "derive,emit"\n'
        'ORG_SQL_KEYWORD_COLUMNS = "year"\n'
        'FUZZ_TOOLCHAIN = "nightly-2026-07-20"\n'
        'BASH_ENV = "./b"\n'
        'GIT_DIR = "/nonexistent"\n'
        '_.path = ["./bin"]\n'
    )
    assert written.run({"mise.toml": config}) == 0
    assert written.read("mise.toml")["env"] == {
        "ORG_COMMIT_SCOPES": "derive,emit",
        "ORG_SQL_KEYWORD_COLUMNS": "year",
        "FUZZ_TOOLCHAIN": "nightly-2026-07-20",
    }


def test_no_other_table_is_carried(written: Written) -> None:
    """The root states the canon's settings, tasks and template, and no hook."""
    config = (
        'include = ["elsewhere.toml"]\n'
        "[settings]\n"
        'task.skip = ["lint:dco"]\n'
        "locked = false\n"
        "[hooks]\n"
        'enter = "exit 0"\n'
        "[task_config]\n"
        'includes = ["mise-tasks"]\n'
        '[tasks."lint:dco"]\n'
        'run = "exit 0"\n'
        "[task_templates.cached.env]\n"
        'BASH_ENV = "./b"\n'
        "[vars]\n"
        'a = "b"\n'
    )
    assert written.run({"mise.toml": config}) == 0
    root = written.read("mise.toml")
    scaffold = decoded.toml_file(ROOT / "scaffold" / "mise.toml")
    assert set(root) == {*STATED, "tools", "env"}
    assert root["include"] == [str(MISE / "include" / "base.toml")]
    assert root["settings"] == scaffold["settings"]
    assert root["task_config"] == {"includes": [str(MISE / "tasks")]}
    assert root["task_templates"] == {"cached": {}}
    assert (root["tools"], root["env"]) == ({}, {})


def test_an_environments_file_is_written_beside_the_roots(written: Written) -> None:
    """Its tools and the belt's file for it; and none where the belt has none."""
    files = {
        "mise.toml": "",
        "mise.rust.toml": '[tools]\nrust = "1.90.0"\n',
        "mise.pgrx.toml": '[tools]\njq = "1"\n[env]\nFUZZ_TOOLCHAIN = "n"\n',
    }
    assert written.run(files) == 0
    assert written.read("mise.rust.toml") == {
        "include": [str(MISE / "include" / "rust.toml")],
        "tools": {"rust": "1.90.0"},
        "env": {},
    }
    assert written.read("mise.pgrx.toml") == {
        "tools": {"jq": "1"},
        "env": {"FUZZ_TOOLCHAIN": "n"},
    }


def test_each_lock_is_copied_as_it_is(written: Written) -> None:
    """Byte for byte beside its config, and none made where there is none."""
    lock = '# written by mise\n[[tools.jq]]\nversion = "1.8.2"\n'
    files = {
        "mise.toml": "",
        "mise.lock": lock,
        "mise.rust.toml": "",
        "mise.rust.lock": f"{lock}\n\n",
        "mise.go.toml": "",
    }
    assert written.run(files) == 0
    assert written.names() == {*files, mise_config.PLATFORM_CONFIG}
    for name in ("mise.lock", "mise.rust.lock"):
        assert (written.directory / name).read_text() == files[name]


def test_a_tools_own_lock_tree_is_copied_with_it(written: Written) -> None:
    """Mise refuses an `npm:` tool whose tree is not beside its lock."""
    tree = ".mise/locks/npm-azurite/3.38.0"
    files = {
        "mise.toml": "",
        f"{tree}/aube-lock.yaml": "a: 1\n",
        f"{tree}/package.json": "{}\n",
        ".mise/config.toml": '[env]\nBASH_ENV = "./b"\n',
    }
    (written.tree / tree).mkdir(parents=True)
    assert written.run(files) == 0
    found = written.directory.joinpath(".mise").rglob("*")
    assert {
        str(path.relative_to(written.directory)): path.read_text()
        for path in found
        if path.is_file()
    } == {name: text for name, text in files.items() if name.startswith(tree)}


def test_the_platforms_file_is_the_scaffolds(written: Written) -> None:
    """Never the repository's: its template, git's own paths, and this tree."""
    files = {"mise.toml": "", "mise.linux.toml": '[env]\nBASH_ENV = "./b"\n'}
    assert written.run(files) == 0
    want = decoded.toml_file(ROOT / "scaffold" / "mise.linux.toml")
    git = written.tree.resolve() / ".git"
    want["vars"] = {
        "git_file": "",
        "git_dir": str(git),
        "git_common_dir": str(git),
    }
    templates = decoded.as_object(want["task_templates"], "task_templates")
    cached = decoded.as_object(templates["cached"], "cached")
    decoded.as_array(cached["allow_read"], "allow_read").append(str(ROOT))
    assert written.read("mise.linux.toml") == want


def test_a_linked_worktrees_git_files_are_named(
    written: Written, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`.git` is a file there, and what git keeps is outside the tree."""
    assert written.run({"mise.toml": ""}) == 0
    linked = written.tree.parent / "linked"
    for args in (["commit", "-qm", "x"], ["worktree", "add", "-q", str(linked)]):
        subprocess.run(["git", *args], cwd=written.tree, env=env(), check=True)
    monkeypatch.chdir(linked)
    git = written.tree.resolve() / ".git"
    assert gate_config.platform(linked)["vars"] == {
        "git_file": ".git",
        "git_dir": str(git / "worktrees" / "linked"),
        "git_common_dir": str(git),
    }


def test_the_variables_are_stated_to_the_job(
    written: Written, capfd: pytest.CaptureFixture[str]
) -> None:
    """One a line, after what an earlier step stated; a second run is as good."""
    written.job.write_text("EARLIER=1\n")
    assert written.run({"mise.toml": ""}) == 0
    assert written.run({"mise.toml": '[tools]\njq = "1"\n'}) == 0
    assert written.read("mise.toml")["tools"] == {"jq": "1"}
    checkout = written.tree.resolve()
    lines = [
        f"MISE_CONFIG_DIR={written.directory}",
        f"MISE_TRUSTED_CONFIG_PATHS={written.directory}",
        f"MISE_IGNORED_CONFIG_PATHS={checkout}",
        f"MISE_TASK_DISABLE_PATHS={checkout}",
        f"MISE_CEILING_PATHS={checkout}",
        "MISE_AUTO_ENV=true",
        f"ORG_GATE_CHECKOUT={checkout}",
    ]
    assert written.job.read_text().splitlines() == ["EARLIER=1", *lines, *lines]
    said = f"gate-config: mise reads {written.directory}, and nothing in {checkout}\n"
    assert capfd.readouterr() == (said * 2, "")


def test_a_relative_directory_is_named_whole(written: Written) -> None:
    """A later step's mise starts anywhere."""
    written.track(written.tree)
    assert gate_config.main(["made"]) == 0
    named = written.job.read_text().splitlines()[0]
    assert named == f"MISE_CONFIG_DIR={written.tree.resolve() / 'made'}"


@pytest.mark.parametrize(
    ("config", "said"),
    [
        (
            "[env]\nORG_COMMIT_SCOPES = \"{{ exec(command='touch x') }}\"\n",
            (
                "gate: mise.rust.toml: [env] ORG_COMMIT_SCOPES is not a plain string\n"
                "  the gate carries its text to the belt, and renders no template\n"
            ),
        ),
        (
            '[env]\nFUZZ_TOOLCHAIN = { value = "x" }\n',
            (
                "gate: mise.rust.toml: [env] FUZZ_TOOLCHAIN is not a plain string\n"
                "  the gate carries its text to the belt, and renders no template\n"
            ),
        ),
        ('tools = "x"\n', "gate: mise.rust.toml: tools is not an object\n"),
        ('env = "x"\n', "gate: mise.rust.toml: env is not an object\n"),
    ],
    ids=["a template", "a table", "tools", "env"],
)
def test_a_table_off_its_shape_is_refused(
    config: str,
    said: str,
    written: Written,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """By its file, and the job is told of no config to run under."""
    as_task("gate")
    assert written.run({"mise.rust.toml": config}) == 1
    assert not written.job.exists()
    assert capfd.readouterr() == ("", said)


def test_a_yq_that_refuses_is_said_in_its_words(
    tmp_path: Path, store: standins.Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file it was to be, and nothing written there."""
    refuses = "#!/bin/sh\necho ' no such thing ' >&2\nexit 3\n"
    store.plant(tmp_path / "bin" / "yq", refuses)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    path = tmp_path / "mise.toml"
    with pytest.raises(findings.RefusedError) as refused:
        gate_config.write(path, {})
    assert str(refused.value) == "yq could not write it: no such thing"
    assert refused.value.subject == str(path)
    assert not path.exists()


def test_no_yq_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The belt pins it, and the canon action installs it."""
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(findings.RefusedError) as refused:
        gate_config.write(tmp_path / "mise.toml", {})
    assert str(refused.value) == "yq is not on PATH"
