"""Table tests for `belt gate-config`, the config of the belt's own checks (#3550).

Each row is a repository, and what the command writes for it, read back as
TOML: the canon's own files, by their paths and with the canon's locks, and
of the repository's the documented names of its `[env]` alone. The rows that
start a real mise under what is written are tests/repo/test_gate_config.py's.
"""

from __future__ import annotations

import re
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import (
    canon_files,
    decoded,
    findings,
    gate_config,
    launcher,
    mise_config,
    tracked,
)
from belt.tree import MISE, ROOT
from tests.support.answering import Answer, answering

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

SCAFFOLD = ROOT / "scaffold"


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
        """Track the files, and write the gate's config.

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


def test_the_root_config_is_the_canons_alone(
    written: Written,
) -> None:
    """Its tools, settings, tasks, hooks, templates and includes are not in it."""
    config = (
        'include = ["elsewhere.toml"]\n'
        "[settings]\n"
        'task.skip = ["lint:dco"]\n'
        "locked = false\n"
        "[tools]\n"
        'python = "path:./fake"\n'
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
    assert written.read("mise.toml") == {
        "include": [str(MISE / "include" / "base.toml")],
        "settings": decoded.toml_file(SCAFFOLD / canon_files.SETTINGS)["settings"],
        "task_config": {"includes": [str(MISE / "tasks")]},
        "task_templates": {"cached": {}},
        "env": {},
    }


def test_a_documented_name_is_carried_and_another_is_not(written: Written) -> None:
    """The three a belt command reads, and none of what mise acts on."""
    config = (
        "[env]\n"
        'ORG_COMMIT_SCOPES = "derive,emit"\n'
        'ORG_SQL_KEYWORD_COLUMNS = "year \\"x\\""\n'
        'FUZZ_TOOLCHAIN = "nightly-2026-07-20"\n'
        'BASH_ENV = "./b"\n'
        'GIT_DIR = "/nonexistent"\n'
        '_.path = ["./bin"]\n'
    )
    assert written.run({"mise.toml": config}) == 0
    assert written.read("mise.toml")["env"] == {
        "ORG_COMMIT_SCOPES": "derive,emit",
        "ORG_SQL_KEYWORD_COLUMNS": 'year "x"',
        "FUZZ_TOOLCHAIN": "nightly-2026-07-20",
    }


def test_an_environment_the_repository_tracks_is_written_and_no_other(
    written: Written,
) -> None:
    """The canon's file and lock of it, never the repository's (#3589).

    `python` is the canon's and not tracked; `pgrx` and `linux` are tracked,
    and the canon has no include for either.
    """
    files = {
        "mise.toml": "",
        "mise.lock": "a = 1\n",
        "mise.rust.toml": '[tools]\nrust = "1.90.0"\n[env]\nFUZZ_TOOLCHAIN = "n"\n',
        "mise.rust.lock": "b = 1\n",
        "mise.pgrx.toml": "",
        "mise.linux.toml": '[env]\nBASH_ENV = "./b"\n',
    }
    assert written.run(files) == 0
    assert (MISE / "include" / "python.toml").is_file()
    assert written.read("mise.rust.toml") == {
        "include": [str(MISE / "include" / "rust.toml")]
    }
    locks = {"mise.lock", "mise.rust.lock"}
    for lock in locks:
        assert (written.directory / lock).read_bytes() == (ROOT / lock).read_bytes()
    assert {path.name for path in written.directory.iterdir()} == {
        ".mise",
        *locks,
        *(lock.replace(".lock", ".toml") for lock in locks),
        "miserc.toml",
        "mise.linux.toml",
    }


def test_the_locks_trees_are_beside_them(written: Written) -> None:
    """Each by the path its lock names, the canon's bytes; twice as well (#3618)."""
    assert written.run({"mise.toml": "", "mise.pypi.toml": ""}) == 0
    assert written.run({}) == 0
    lock = (written.directory / "mise.pypi.lock").read_text()
    trees = re.findall(r'(?m)^uv = \{ path = "([^"]+)"', lock)
    assert len(trees) == lock.count("[[tools.")
    for tree in trees:
        for name in ("uv.lock", "pyproject.toml"):
            held = (written.directory / tree / name).read_bytes()
            assert held == (ROOT / tree / name).read_bytes()


def test_an_environments_file_git_does_not_track_is_not_one(written: Written) -> None:
    """As in another's clone, which would not have it."""
    written.track(written.tree)
    (written.tree / "mise.rust.toml").write_text("")
    assert gate_config.main([str(written.directory)]) == 0
    assert not (written.directory / "mise.rust.toml").exists()


def test_the_file_mise_reads_first_is_the_scaffolds(written: Written) -> None:
    """Under the name it has in a directory of config."""
    assert written.run({"mise.toml": ""}) == 0
    miserc = written.directory / "miserc.toml"
    assert miserc.read_bytes() == (SCAFFOLD / ".miserc.toml").read_bytes()


def test_a_repository_with_no_root_config_states_nothing(written: Written) -> None:
    """One git does not track is not read either."""
    written.track(written.tree)
    (written.tree / "mise.toml").write_text('[env]\nORG_COMMIT_SCOPES = "a"\n')
    assert gate_config.main([str(written.directory)]) == 0
    assert written.read("mise.toml")["env"] == {}


def test_the_platforms_file_is_the_scaffolds(written: Written) -> None:
    """Its template, with git's own paths, and this tree among what is read."""
    assert written.run({"mise.toml": ""}) == 0
    want = decoded.toml_file(SCAFFOLD / mise_config.PLATFORM_CONFIG)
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
    assert gate_config.platform()["vars"] == {
        "git_file": ".git",
        "git_dir": str(git / "worktrees" / "linked"),
        "git_common_dir": str(git),
    }


def test_a_tree_git_does_not_know_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In git's words: a cached lint would be let read nothing of its own."""
    monkeypatch.chdir(tmp_path)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not say where it keeps its files \(exit 128\): ",
    ):
        gate_config.platform()


@pytest.mark.parametrize(
    ("template", "said"),
    [
        ("task_templates = 1\n", "task_templates is not an object"),
        ("[task_templates]\ncached = 1\n", "cached is not an object"),
        ("[task_templates.cached]\nallow_read = 1\n", "allow_read is not a list"),
    ],
)
def test_a_scaffold_of_another_shape_is_refused(
    template: str, said: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By the part that is not what this adds to."""
    (tmp_path / "mise.linux.toml").write_text(template)
    monkeypatch.setattr(gate_config, "SCAFFOLD", tmp_path)
    with pytest.raises(decoded.UndecodableError, match=f"^{said}$"):
        gate_config.platform()


def test_the_variables_are_stated_to_the_job(
    written: Written, capfd: pytest.CaptureFixture[str]
) -> None:
    """One a line, after what an earlier step stated; a second run is as good."""
    written.job.write_text("EARLIER=1\n")
    assert written.run({"mise.toml": ""}) == 0
    assert written.run({"mise.toml": '[env]\nORG_COMMIT_SCOPES = "a"\n'}) == 0
    assert written.read("mise.toml")["env"] == {"ORG_COMMIT_SCOPES": "a"}
    checkout = written.tree.resolve()
    lines = [
        f"MISE_CONFIG_DIR={written.directory}",
        f"MISE_IGNORED_CONFIG_PATHS={checkout}",
        f"MISE_TASK_DISABLE_PATHS={checkout}",
        f"MISE_CEILING_PATHS={checkout}",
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


NOT_PLAIN = (
    "gate: mise.toml: [env] {} is not a plain string\n"
    "  the gate carries its text to the belt, and renders no template\n"
)


@pytest.mark.parametrize(
    ("config", "said"),
    [
        (
            "[env]\nORG_COMMIT_SCOPES = \"{{ exec(command='touch x') }}\"\n",
            NOT_PLAIN.format("ORG_COMMIT_SCOPES"),
        ),
        (
            '[env]\nFUZZ_TOOLCHAIN = { value = "x" }\n',
            NOT_PLAIN.format("FUZZ_TOOLCHAIN"),
        ),
        ('env = "x"\n', "gate: mise.toml: env is not an object\n"),
    ],
    ids=["a template", "a table", "no table"],
)
def test_an_env_off_its_shape_is_refused(
    config: str,
    said: str,
    written: Written,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """By its file, before anything is written or stated."""
    as_task("gate")
    assert written.run({"mise.toml": config}) == 1
    assert capfd.readouterr() == ("", said)
    assert not written.directory.exists()
    assert not written.job.exists()


def test_a_yq_that_refuses_is_said_in_its_words(
    tmp_path: Path, store: standins.Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A byte that is not UTF-8 escaped; the file it was to be, and none there."""
    refuses = "#!/bin/sh\nprintf ' no such \\377 ' >&2\nexit 3\n"
    store.plant(tmp_path / "bin" / "yq", refuses)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    path = tmp_path / "mise.toml"
    with pytest.raises(findings.RefusedError) as refused:
        gate_config.write(path, {})
    assert str(refused.value) == "yq could not write it: no such \\xff"
    assert refused.value.subject == str(path)
    assert not path.exists()


def test_a_git_directory_that_is_not_utf8_is_refused() -> None:
    """A path TOML cannot hold is refused, never a traceback (#3679)."""
    with (
        answering(lambda _: Answer(out=b"\xff\n.git\n")),
        pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "),
    ):
        gate_config.platform()
