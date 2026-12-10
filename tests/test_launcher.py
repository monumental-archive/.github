"""The launcher: one way to run a belt command (#2177).

`launch` is called in process for its dispatch. A few rows run the
launcher as a process, the one test of belt Python that does: only a
real process shows that the tree is the application (#2743), that `-I`
keeps a planted `belt` out, and that a command's status reaches the
shell.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, tracked
from belt.testing import property_runner
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

PYTHON = os.environ.get("ORG_PYTHON") or sys.executable
USAGE = "usage: belt [-h] command\n"
# The status a planted refusal carries: neither 1 nor 0.
REFUSED_STATUS = 3
# A command module planted in a tree: its own words and status, so only
# that tree's package can be the one that answered.
PLANTED_COMMAND = (
    f"def main(argv):\n    print('planted', argv)\n    return {REFUSED_STATUS}\n"
)
TYPES_REFUSED = (
    "usage: belt python-types [-h]\n"
    "belt python-types: error: unrecognized arguments: --no-such-flag\n"
)


def run(
    *argv: str, make_env: support.Env, **env: str
) -> subprocess.CompletedProcess[str]:
    """Run the launcher as the call sites do.

    Returns:
        The finished process.

    """
    return subprocess.run(
        [PYTHON, "-I", str(support.CANON), *argv],
        env=make_env(**env),
        capture_output=True,
        text=True,
    )


@pytest.mark.belt_child
def test_the_tree_is_the_application(
    tmp_path: Path, belt: support.Belt, env: support.Env
) -> None:
    """`-I <tree> <command>`: the tree's own package answers (#2743).

    The planted tree's `testing-adoption` is a stand-in, so its words
    and status are the tree's, not the canon's.
    """
    tree = belt(
        tmp_path / "tree", stubs={"belt/testing_adoption.py": PLANTED_COMMAND}
    ).parent
    done = subprocess.run(
        [PYTHON, "-I", str(tree), "testing-adoption", "x"],
        env=env(),
        capture_output=True,
        text=True,
    )
    assert (done.stdout, done.stderr) == ("planted ['x']\n", "")
    assert done.returncode == REFUSED_STATUS


@pytest.mark.belt_child
def test_the_package_is_no_application(
    tmp_path: Path, belt: support.Belt, env: support.Env
) -> None:
    """`-I <tree>/belt`: Python's own refusal, one way to start the belt."""
    package = belt(tmp_path / "tree").parent / "belt"
    done = subprocess.run(
        [PYTHON, "-I", str(package), "testing-adoption"],
        env=env(),
        capture_output=True,
        text=True,
    )
    said = f"{PYTHON}: can't find '__main__' module in {str(package)!r}\n"
    assert (done.stdout, done.stderr) == ("", said)
    assert done.returncode == 1


@pytest.mark.belt_child
def test_a_planted_belt_on_pythonpath_never_answers(
    tmp_path: Path, env: support.Env
) -> None:
    """-I: a `belt` package on PYTHONPATH is not the one that runs."""
    planted = tmp_path / "belt"
    planted.mkdir()
    (planted / "__init__.py").write_text("")
    (planted / "testing_adoption.py").write_text(
        "def main(argv):\n    print('planted')\n    return 0\n"
    )
    done = run(
        "testing-adoption", "--no-such-flag", PYTHONPATH=str(tmp_path), make_env=env
    )
    assert "planted" not in done.stdout
    assert done.stderr == (
        "usage: belt testing-adoption [-h]\n"
        "belt testing-adoption: error: unrecognized arguments: --no-such-flag\n"
    )
    assert done.returncode == support.USAGE


@pytest.mark.belt_child
def test_an_unknown_command_exits_2_with_its_message(env: support.Env) -> None:
    """A name no module has: 2, the usage line."""
    done = run("no-such-command", make_env=env)
    assert done.returncode == support.USAGE
    assert done.stderr == (f"{USAGE}belt: error: unknown command 'no-such-command'\n")
    assert not done.stdout


@pytest.mark.belt_child
def test_a_commands_status_reaches_the_shell(env: support.Env) -> None:
    """`python-types` with a flag it lacks is its usage error, 2, through the shell."""
    done = subprocess.run(
        [
            "bash",
            "-c",
            (
                f'"{PYTHON}" -I "{support.CANON}" python-types --no-such-flag;'
                ' echo "status $?"'
            ),
        ],
        env=env(),
        capture_output=True,
        text=True,
    )
    assert done.stdout == "status 2\n"
    assert done.stderr == TYPES_REFUSED


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        pytest.param(
            [],
            f"{USAGE}belt: error: the following arguments are required: command\n",
            id="no command",
        ),
        pytest.param(
            ["--no-such-flag"],
            f"{USAGE}belt: error: the following arguments are required: command\n",
            id="a flag",
        ),
        pytest.param(
            ["testing_adoption"],
            f"{USAGE}belt: error: unknown command 'testing_adoption'\n",
            id="underscores",
        ),
        pytest.param(
            ["not-a.name"],
            f"{USAGE}belt: error: unknown command 'not-a.name'\n",
            id="not an identifier",
        ),
        pytest.param(
            ["tree"],
            f"{USAGE}belt: error: unknown command 'tree'\n",
            id="a module with no main",
        ),
        pytest.param(
            ["gate-surface"],
            f"{USAGE}belt: error: unknown command 'gate-surface'\n",
            id="the surface is typed, no longer a command (#2455)",
        ),
        pytest.param(
            ["msrv-plan"],
            f"{USAGE}belt: error: unknown command 'msrv-plan'\n",
            id="the plan is typed, no longer a command (#2444)",
        ),
    ],
)
def test_a_call_that_names_no_command_is_a_usage_error(
    argv: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each way of naming no command: 2 and the usage line, nothing run."""
    with pytest.raises(SystemExit) as ended:
        launcher.launch(argv)
    assert ended.value.code == support.USAGE
    written = capsys.readouterr()
    assert written.err == message
    assert not written.out


def test_a_command_gets_its_arguments_and_its_name(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The rest of argv is the command's; argv[0] becomes the command."""
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        launcher.launch(["python-types", "--no-such-flag"])
    assert ended.value.code == support.USAGE
    assert sys.argv == ["python-types", "--no-such-flag"]
    assert capsys.readouterr().err == TYPES_REFUSED


def test_measure_is_no_mode_of_pgrx_test(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """coverage-measure measures in process (#2444): a mode is a usage error."""
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        launcher.launch(["pgrx-test", "measure"])
    assert ended.value.code == support.USAGE
    assert "unrecognized arguments: measure" in capsys.readouterr().err


def test_a_release_command_is_found_in_its_package(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The packages are searched in order: belt.release's matrix answers."""
    with pytest.raises(SystemExit) as ended:
        launcher.launch(["matrix"])
    assert ended.value.code == support.USAGE
    assert capsys.readouterr().err == (
        "usage: belt matrix [-h] {targets,pgrx-extension,pgrx-images,base-images}"
        " ...\nbelt matrix: error: the following arguments are required: mode\n"
    )


def test_a_venv_command_is_found_in_belt_testing() -> None:
    """`property-runner` is one command name from its testing package (#2229)."""
    assert launcher.found("property-runner") is property_runner
    assert support.command_module("property-runner") == (
        support.PACKAGE / "testing" / "property_runner.py"
    )


def test_every_command_name_is_one_modules() -> None:
    """No module name is shared by two packages: a name is one command."""
    owners: dict[str, list[str]] = {}
    for package in launcher.PACKAGES:
        spec = importlib.util.find_spec(package)
        assert spec is not None
        assert spec.submodule_search_locations is not None
        for where in spec.submodule_search_locations:
            for name in sorted(p.name for p in Path(where).iterdir()):
                if name.endswith(".py") and not name.startswith("__"):
                    owners.setdefault(name[:-3], []).append(package)
    shared = {name: found for name, found in owners.items() if len(found) > 1}
    assert shared == {}


class Planted:
    """A command module whose `main` may write a finding, then returns."""

    def __init__(self, status: int, finding: str) -> None:
        """Hold the status `main` returns and the finding it writes, if any."""
        self.status = status
        self.finding = finding
        self.argv: list[str] | None = None

    def main(self, argv: list[str]) -> int:
        """Write the finding when there is one, and return the status.

        Returns:
            The planted status.

        """
        self.argv = argv
        if self.finding:
            findings.finding("", self.finding)
        return self.status


@pytest.mark.parametrize(
    ("status", "finding", "want"),
    [
        pytest.param(0, "a planted finding", 1, id="a finding and 0 is red"),
        pytest.param(0, "", 0, id="no finding and 0 is green"),
        pytest.param(2, "", 2, id="no finding and 2 is 2"),
        pytest.param(2, "a planted finding", 2, id="a finding and 2 is 2"),
        pytest.param(1, "a planted finding", 1, id="a finding and 1 is 1"),
    ],
)
def test_a_command_that_wrote_a_finding_never_exits_0(
    status: int,
    finding: str,
    want: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A finding is red through the launcher, whatever `main` returned (#2280).

    The count is this process's, so the row starts it at none.
    """
    monkeypatch.setattr(findings, "_count", [0])
    monkeypatch.setattr(sys, "argv", ["belt"])
    planted = Planted(status, finding)

    def found(command: str) -> Planted:
        assert command == "planted"
        return planted

    monkeypatch.setattr(launcher, "found", found)
    assert launcher.launch(["planted"]) == want
    said = f"planted: {finding}\n" if finding else ""
    assert capsys.readouterr().err == said
    assert planted.argv == []


def test_main_is_handed_the_rest_of_argv(monkeypatch: pytest.MonkeyPatch) -> None:
    """The arguments after the command reach `main` itself, as typed."""
    monkeypatch.setattr(findings, "_count", [0])
    monkeypatch.setattr(sys, "argv", ["belt"])
    planted = Planted(0, "")

    def found(command: str) -> Planted:
        assert command == "planted"
        return planted

    monkeypatch.setattr(launcher, "found", found)
    assert launcher.launch(["planted", "--flag", "--", "x"]) == 0
    assert planted.argv == ["--flag", "--", "x"]


def test_the_help_is_argparses(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`belt --help` names the launcher, what it does and its argument."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        launcher.launch(["--help"])
    assert ended.value.code == 0
    assert capsys.readouterr() == (
        (
            f"{USAGE}\n"
            "Run one of the belt's commands\n\n"
            "positional arguments:\n"
            "  command     a module's name, dashes for underscores\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )


class Raising:
    """A command module whose `main` raises the error it makes, as the command."""

    def __init__(self, make: Callable[[], Exception]) -> None:
        """Hold how `main` makes the error it raises."""
        self.make = make

    def main(self, argv: list[str]) -> int:
        """Raise the error, made inside the command, always."""
        assert not argv
        raise self.make()


def raising(monkeypatch: pytest.MonkeyPatch, make: Callable[[], Exception]) -> None:
    """Make `planted` the command whose `main` raises what `make` makes."""
    monkeypatch.setattr(findings, "_count", [0])
    monkeypatch.setattr(sys, "argv", ["belt"])
    planted = Raising(make)

    def found(command: str) -> Raising:
        assert command == "planted"
        return planted

    monkeypatch.setattr(launcher, "found", found)


def test_a_git_that_cannot_answer_is_one_finding(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The one error is reported once, here, as one finding (#2453)."""
    raising(monkeypatch, lambda: tracked.GitUnanswerableError("x"))
    assert launcher.launch(["planted"]) == 1
    assert capsys.readouterr() == ("", "planted: x\n")
    assert findings.written() == 1


def test_a_refusal_is_its_one_finding_and_its_status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The refusal carries its words; the launcher writes them once (#2675)."""
    raising(
        monkeypatch,
        lambda: findings.RefusedError("m", ["d"], subject="s", status=REFUSED_STATUS),
    )
    assert launcher.launch(["planted"]) == REFUSED_STATUS
    assert capsys.readouterr() == ("", "planted: s: m\n  d\n")
    assert findings.written() == 1


def test_ended_is_the_calls_status(monkeypatch: pytest.MonkeyPatch) -> None:
    """A body that returns: its status; one that returns nothing: 0."""
    monkeypatch.setattr(findings, "_count", [0])
    assert launcher.ended(lambda: REFUSED_STATUS) == REFUSED_STATUS
    assert launcher.ended(lambda: None) == 0
    assert findings.written() == 0


def test_ended_writes_a_refusal_once_and_is_its_status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The one ending a row and the launcher share (#2675)."""
    monkeypatch.setattr(findings, "_count", [0])
    monkeypatch.setenv("MISE_TASK_NAME", "t")

    refusal = findings.RefusedError("m", ["d"], status=REFUSED_STATUS)

    def refuses() -> int:
        raise refusal

    assert launcher.ended(refuses) == REFUSED_STATUS
    assert capsys.readouterr() == ("", "t: m\n  d\n")
    assert findings.written() == 1


def test_ended_writes_an_annotated_refusal_as_its_annotation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A refusal that asks for an annotation is written as one (#2690)."""
    monkeypatch.setattr(findings, "_count", [0])
    monkeypatch.setenv("MISE_TASK_NAME", "t")
    refusal = findings.RefusedError("m", ["d"], annotate=True)

    def refuses() -> int:
        raise refusal

    assert launcher.ended(refuses) == 1
    assert capsys.readouterr() == ("", "::error::t: m\n  d\n")


def test_ended_holds_a_finding_red_per_call(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A 0 after a finding is 1; the next call, writing none, is 0 (#2690).

    The count is compared per call, so one test process ends many
    commands as production ends each.
    """
    monkeypatch.setattr(findings, "_count", [0])
    monkeypatch.setenv("MISE_TASK_NAME", "t")

    def writes() -> int:
        findings.finding("", "m")
        return 0

    assert launcher.ended(writes) == 1
    assert launcher.ended(lambda: 0) == 0
    assert capsys.readouterr() == ("", "t: m\n")
    assert findings.written() == 1


def test_ended_keeps_a_red_status_after_a_finding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A body that wrote and returned its own red: that status, not 1."""
    monkeypatch.setattr(findings, "_count", [0])

    def writes() -> int:
        findings.finding("", "m")
        return REFUSED_STATUS

    assert launcher.ended(writes) == REFUSED_STATUS


def test_any_other_error_keeps_its_traceback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the one error is caught: another is never a finding."""
    raising(monkeypatch, lambda: RuntimeError("y"))
    with pytest.raises(RuntimeError, match=r"^y$"):
        launcher.launch(["planted"])
    assert findings.written() == 0
