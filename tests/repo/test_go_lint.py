"""`lint:go` run as mise runs it, before the real golangci-lint (#3864).

What golangci-lint says of a module under a config is a fact of the real tool,
so these rows start the task's file on a planted module with the one the belt
pins, and the machine's own go. The module takes nothing but itself, so nothing
is fetched. The decisions of the belt's own code are tests/unit/'s.
"""

import fcntl
import subprocess
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.repo import support as repo_support
    from tests.support import shared as support

type Linted = Callable[[str, str], subprocess.CompletedProcess[str]]

OWN = r"""---
linters:
  settings:
    forbidigo:
      forbid:
        - pattern: ^gh\.List$
          msg: count through inside
  exclusions:
    rules:
      - path: ^inside/
        linters:
          - forbidigo
...
"""
MODULE = {
    "go.mod": "module example.com/it\n\ngo 1.25\n",
    ".golangci.yml": OWN,
    "gh/gh.go": (
        "// Package gh lists.\npackage gh\n\n"
        "// List counts what there is.\nfunc List() int {\n\treturn 1\n}\n"
    ),
}


def calls(package: str) -> str:
    """Write a package that calls what the module's pattern forbids.

    Returns:
        Its source.

    """
    return (
        f"// Package {package} counts.\npackage {package}\n\n"
        'import "example.com/it/gh"\n\n'
        "// Count calls the listing.\nfunc Count() int {\n\treturn gh.List()\n}\n"
    )


def repeats(package: str) -> str:
    """Write a file of a package that says one string three times.

    Returns:
        Its source.

    """
    return (
        f"package {package}\n\n"
        "// Names gives one name three times.\nfunc Names() []string {\n"
        '\treturn []string{"repeated", "repeated", "repeated"}\n}\n'
    )


@pytest.fixture
def linted(
    tmp_path: Path,
    env: support.Env,
    track: support.Track,
    task_run: repo_support.TaskRunner,
    machine_pins: None,
) -> Linted:
    """Give a row its runner: the module with one file more, by the task.

    Returns:
        The runner: the finished run, both streams captured.

    """
    del machine_pins

    def run(path: str, text: str) -> subprocess.CompletedProcess[str]:
        tree = tmp_path / "tree"
        for name, source in {**MODULE, path: text}.items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(source)
        track(tree)
        as_mise = task_run("lint:go")
        return subprocess.run(
            as_mise.argv,
            cwd=tree,
            env=env(MISE_OFFLINE="1", GOTOOLCHAIN="local") | as_mise.env,
            capture_output=True,
            text=True,
        )

    return run


@pytest.mark.parametrize(
    ("path", "text", "said"),
    [
        pytest.param("gh/gh_test.go", repeats("gh_test"), "", id="a test repeats"),
        pytest.param("gh/a.go", repeats("gh"), "gh/a.go:5:", id="the code repeats"),
        pytest.param("inside/a.go", calls("inside"), "", id="a ban where it is off"),
        pytest.param(
            "outside/a.go",
            calls("outside"),
            (
                "outside/a.go:8:9: use of `gh.List` forbidden because"
                ' "count through inside" (forbidigo)'
            ),
            id="a ban where it is on",
        ),
    ],
)
def test_a_module_is_judged_by_the_policy_and_its_own_bans(
    linted: Linted, path: str, text: str, said: str
) -> None:
    """A test's repeated string is its data; a path is off the ban alone."""
    done = linted(path, text)
    assert done.returncode == int(bool(said)), done.stdout + done.stderr
    assert said in done.stdout
    assert ("1 module(s) linted" in done.stdout) is not bool(said)


def test_a_clean_module_is_green_while_the_lock_is_held(
    linted: Linted, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another golangci-lint holds its lock for as long as it runs (#3995)."""
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    with (tmp_path / "golangci-lint.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        done = linted("gh/gh.go", MODULE["gh/gh.go"])
    assert done.returncode == 0, done.stdout + done.stderr
    assert "lint:go: 1 module(s) linted and format-checked" in done.stdout
