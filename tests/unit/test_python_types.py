"""lint:python-types' command and its two readers, in this process (#1604, #2706).

The command: no Python tracked is the task's skip, before mypy is
asked; a mypy missing or not the belt's pin, and two files that would
be one module, are refusals raised for the launcher to write; and the
pin's reading. The `typed` rows run it from a planted tree with
a stand-in `mypy` on PATH, which records each run and prints and exits
as the row says: they hold what mypy is asked and what its answer
makes red. The seams a file holds (#1697) and the import roots, each by
its reader. The rows that run the real mypy, for what the delivered
config makes it refuse, are tests/repo/test_python_types.py's.
"""

import os
from typing import TYPE_CHECKING

import pytest

from belt import (
    decoded,
    findings,
    pytest_env,
    python_roots,
    python_types,
    python_types_seams,
)
from belt.tree import MISE
from tests.support import shared as support
from tests.support.python_types import IGNORED, TASK, Run, run

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins

# The stand-in mypy. Each run is a line of `runs` beside it: MYPYPATH,
# then the arguments, tab-separated.
MYPY = r"""#!/usr/bin/env bash
if [[ $* == --version ]]; then
  echo "${STUB_VERSION}"
  exit "${STUB_VERSION_STATUS:-0}"
fi
(IFS=$'\t'; echo "${MYPYPATH}"$'\t'"$*") >> "${BASH_SOURCE[0]%/*}/runs"
[[ -z ${STUB_OUT:-} ]] || echo "${STUB_OUT}"
[[ -z ${STUB_ERR:-} ]] || echo "${STUB_ERR}" >&2
exit "${STUB_STATUS:-0}"
"""
# The interpreter the stand-in pytest environment names.
VENV = "the-venv-python"
# How each run of mypy begins, after MYPYPATH: the belt's own config.
ASKED = ["--config-file", str(MISE / "mypy.ini"), "--python-executable"]
CLEAN = {"a.py": "X: int = 1\n"}
ERROR = 'a.py:1: error: Expression has type "Any"  [misc]'
EXITED = (
    f"{TASK}: mypy exited 1; findings above, fixed in the code,"
    " never by lowering a level\n"
)


@pytest.fixture
def pin() -> str:
    """Read the belt's mypy pin.

    Returns:
        The pinned version.

    """
    return python_types.pinned(MISE)


class Typed:
    """The command over planted files, with the stand-in mypy in `bin_dir`."""

    def __init__(
        self,
        bin_dir: Path,
        command: Callable[[dict[str, str]], Run],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Hold the stand-in's directory and the command."""
        self.bin_dir = bin_dir
        self.command = command
        self.monkeypatch = monkeypatch

    def __call__(self, files: dict[str, str], **stub: str) -> Run:
        """Run the command over `files`, `stub` the stand-in's environment.

        Returns:
            What the run left.

        """
        for name, value in stub.items():
            self.monkeypatch.setenv(name, value)
        return self.command(files)

    def asked(self) -> list[list[str]]:
        """Read what mypy was asked.

        Returns:
            Each run so far: its MYPYPATH, then its arguments.

        """
        runs = self.bin_dir / "runs"
        if not runs.exists():
            return []
        return [line.split("\t") for line in runs.read_text().splitlines()]


@pytest.fixture
def stand_in(
    as_task: Callable[[str], None],
    pin: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
) -> Path:
    """Stand in for the task's mypy and its pytest environment.

    The stand-in mypy is the belt's pin and finds nothing, unless the
    row says otherwise; the environment is named, never built.

    Returns:
        The directory mypy is in, first on PATH.

    """
    bin_dir = tmp_path / "bin"
    store.plant(bin_dir / "mypy", MYPY)
    monkeypatch.setenv("PATH", str(bin_dir), prepend=os.pathsep)
    monkeypatch.setenv("STUB_VERSION", f"mypy {pin} (compiled: yes)")

    def python() -> str:
        return VENV

    monkeypatch.setattr(pytest_env, "python", python)
    as_task(TASK)
    return bin_dir


@pytest.fixture
def typed(
    stand_in: Path,
    track: support.Track,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Typed:
    """Give a row the command, run in process with the stand-in mypy.

    Returns:
        The runner: `typed(files, STUB_OUT=...)`, then `typed.asked()`.

    """

    def command(files: dict[str, str]) -> Run:
        return run(
            tmp_path / "repo", files, track=track, monkeypatch=monkeypatch, capfd=capfd
        )

    return Typed(stand_in, command, monkeypatch)


def test_no_python_tracked_is_the_task_s_skip(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A tree with no .py or .pyi, a vendored one aside: skipped, mypy never asked."""
    (tmp_path / "README.md").write_text("x\n")
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / "lib.py").write_text("X = 1\n")
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MISE_TASK_NAME", TASK)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    assert python_types.main([]) == 0
    assert capfd.readouterr() == (f"{TASK}: no Python tracked, skipped\n", "")


def test_no_mypy_raises_the_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> None:
    """No mypy on PATH: the refusal, with the remedy, for the launcher."""
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MISE_TASK_NAME", TASK)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    with pytest.raises(findings.RefusedError) as refused:
        python_types.pinned_mypy(MISE)
    got = refused.value
    assert (str(got), got.detail, got.subject, got.status, got.task) == (
        (
            "Python tracked but mypy is missing — the belt pins pipx:mypy;"
            " run: MISE_ENV=python mise install"
        ),
        (support.lacks("python"),),
        "",
        1,
        TASK,
    )


@pytest.mark.parametrize(
    ("version", "status", "named"),
    [
        pytest.param("mypy 0.0.1 (compiled: yes)", "0", "0.0.1", id="a stale install"),
        pytest.param("mypy 0.0.1", "0", "0.0.1", id="two words, the second"),
        pytest.param("mypy", "0", "unknown", id="no version word"),
        pytest.param("mypy 0.0.1", "1", "unknown", id="a failing --version"),
    ],
)
def test_a_mypy_that_is_not_the_pin_is_red(
    version: str,
    status: str,
    named: str,
    typed: Typed,
    pin: str,
) -> None:
    """Named with the pin, before it checks anything.

    `mypy --version` names its version second, and only when it exits 0.
    """
    done = typed(
        CLEAN | {"mise.python.toml": ""},
        STUB_VERSION=version,
        STUB_VERSION_STATUS=status,
    )
    assert done == Run(
        1,
        "",
        f"{TASK}: mypy {named} is running but the belt pins '{pin}'\n"
        "  reinstall: MISE_ENV=python mise install -f pipx:mypy\n",
    )
    assert typed.asked() == []


def test_a_reinstall_names_the_file_the_tree_lacks(typed: Typed) -> None:
    """Without mise.python.toml the reinstall brings nothing (#3589)."""
    done = typed(CLEAN, STUB_VERSION="mypy 0.0.1")
    assert done.err.splitlines()[1:] == [
        "  reinstall: MISE_ENV=python mise install -f pipx:mypy",
        f"  {support.lacks('python')}",
    ]


def test_a_version_of_two_words_is_the_pin(typed: Typed, pin: str) -> None:
    """`mypy <pin>` with nothing after it is the pin."""
    done = typed(CLEAN, STUB_VERSION=f"mypy {pin}")
    assert (done.status, done.err) == (0, "")


@pytest.fixture
def _refused(stand_in: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the pytest environment one that cannot be built."""
    assert stand_in.is_dir()

    def refused() -> str:
        raise findings.RefusedError("it cannot be built")

    monkeypatch.setattr(pytest_env, "python", refused)


@pytest.mark.usefixtures("_refused")
def test_a_refused_pytest_environment_is_red(typed: Typed) -> None:
    """The environment a test is read on cannot be built: red, no mypy run."""
    done = typed({**CLEAN, "test_a.py": "X: int = 1\n"})
    assert done == Run(1, "", f"{TASK}: it cannot be built\n")
    assert typed.asked() == []


def test_an_environment_no_python3_builds_is_refused_in_its_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_task: Callable[[str], None]
) -> None:
    """The refusal itself, under the task's name and no subject."""
    as_task(TASK)
    (tmp_path / "test_a.py").write_text("X: int = 1\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    with pytest.raises(findings.RefusedError) as refused:
        python_types.interpreters(["test_a.py"])
    got = refused.value
    assert (str(got), got.detail, got.subject, got.status, got.task) == (
        (
            "python3 missing — the pytest environment is built on the belt's"
            " python pin; run: mise install"
        ),
        (),
        "",
        1,
        TASK,
    )


@pytest.mark.usefixtures("_refused")
def test_no_test_file_builds_no_pytest_environment(typed: Typed, pin: str) -> None:
    """No file runs on it, so whether it can be built is not asked."""
    assert typed(CLEAN) == Run(0, f"{TASK}: 1 file(s) clean under mypy {pin}\n", "")
    assert typed.asked() == [["", *ASKED, "python3", "a.py"]]


@pytest.mark.parametrize(
    ("files", "checked"),
    [
        pytest.param({"vendor/lib.py": "X = f(\n"}, ["a.py"], id="not a vendored one"),
        pytest.param({"b.pyi": "X: int\n"}, ["a.py", "b.pyi"], id="a stub file"),
        pytest.param(
            {"mypy.ini": "[mypy]\nignore_errors = True\n"},
            ["a.py"],
            id="under the belt's config, not the repository's",
        ),
    ],
)
def test_the_tracked_python_is_checked(
    files: dict[str, str],
    checked: list[str],
    typed: Typed,
    pin: str,
) -> None:
    """Every tracked `.py` and `.pyi` that is the repository's, in one run."""
    done = typed({**CLEAN, **files})
    assert done == Run(
        0, f"{TASK}: {len(checked)} file(s) clean under mypy {pin}\n", ""
    )
    assert typed.asked() == [["", *ASKED, "python3", *checked]]


# The two populations (#2229): each its own mypy, on its own interpreter.
def test_each_population_is_its_own_run(typed: Typed, pin: str) -> None:
    """A command on `python3`, then a test on the venv; both under every root."""
    done = typed({"lib/a.py": "X: int = 1\n", "tools/test_a.py": "X: int = 1\n"})
    assert done == Run(0, f"{TASK}: 2 file(s) clean under mypy {pin}\n", "")
    assert typed.asked() == [
        ["lib:tools", *ASKED, "python3", "lib/a.py"],
        ["lib:tools", *ASKED, VENV, "tools/test_a.py"],
    ]


def test_a_tree_of_tests_alone_is_one_run(typed: Typed) -> None:
    """The population with no file is not run."""
    done = typed({"test_a.py": "X: int = 1\n"})
    assert (done.status, done.err) == (0, "")
    assert typed.asked() == [["", *ASKED, VENV, "test_a.py"]]


@pytest.mark.parametrize("said", [ERROR, "a.py:1: note: X", "a.py:1: note:  "])
def test_a_finding_is_red_with_mypy_s_output_kept(said: str, typed: Typed) -> None:
    """Every character mypy printed, then one newline of the command's own."""
    assert typed(CLEAN, STUB_OUT=said, STUB_STATUS="1") == Run(1, f"{said}\n", EXITED)


def test_a_mypy_that_did_not_judge_is_refused_by_its_status(typed: Typed) -> None:
    """Mypy's 2 is no finding, and the other interpreter is not asked (#3999)."""
    files = {**CLEAN, "test_a.py": "X: int = 1\n"}
    done = typed(files, STUB_OUT="mypy: stopped", STUB_STATUS="2")
    assert done == Run(
        2,
        "mypy: stopped\n",
        f"{TASK}: mypy exited 2: it could not judge every file, and says why above\n",
    )
    assert [asked[4] for asked in typed.asked()] == ["python3"]


def test_a_mypy_a_signal_ends_is_refused_as_the_shell_counts_it(
    typed: Typed, store: standins.Store
) -> None:
    """SIGTERM is 143, 128 and its number, never -15."""
    ended = MYPY.replace('exit "${STUB_STATUS:-0}"', "kill -TERM $$")
    store.plant(typed.bin_dir / "mypy", ended)
    assert typed(CLEAN) == Run(
        143,
        "",
        f"{TASK}: mypy exited 143: it could not judge every file, and says why above\n",
    )


def test_mypy_s_errors_are_printed_with_its_output(typed: Typed) -> None:
    """What mypy writes on stderr is in the output, where the findings point."""
    done = typed(CLEAN, STUB_OUT=ERROR, STUB_ERR="mypy: stopped", STUB_STATUS="1")
    assert done == Run(1, f"{ERROR}\nmypy: stopped\n", EXITED)


def test_mypy_s_output_is_out_before_the_findings(
    typed: Typed, flushed: Callable[[], support.Flushed]
) -> None:
    """The findings say "above": mypy's output is flushed before them."""
    out = flushed()
    done = typed(CLEAN, STUB_OUT=ERROR, STUB_STATUS="1")
    assert done.status == 1
    assert out.at == [f"{ERROR}\n"]


def test_either_run_red_is_red(typed: Typed) -> None:
    """Both runs' findings print, and each red run is a finding."""
    files = {**CLEAN, "test_a.py": "X: int = 1\n"}
    done = typed(files, STUB_OUT=ERROR, STUB_STATUS="1")
    assert done == Run(1, f"{ERROR}\n{ERROR}\n", EXITED * 2)


def test_a_config_mypy_could_not_load_is_red(typed: Typed) -> None:
    """A warning about the config is red, though mypy exits 0."""
    cfg = MISE / "mypy.ini"
    said = f"{cfg}: [mypy]: Unrecognized option: stirct = True"
    assert typed(CLEAN, STUB_OUT=said) == Run(
        1,
        f"{said}\n",
        f"{TASK}: mypy did not load {cfg} cleanly (above)"
        " — its defaults would be in force\n",
    )


def test_every_seam_is_named_in_one_finding(typed: Typed) -> None:
    """Red by file and line though mypy is clean, and mypy is still asked."""
    files = {
        "a.py": "# type: ignore\nX: int = 1\n",
        "b.py": "# mypy: ignore-errors\nf(1)  # type: ignore[arg-type]\n",
        "c.py": "X: int = 1\n",
    }
    assert typed(files) == Run(
        1,
        "",
        f"{TASK}: these lower the org's level for their own file:\n"
        f"  a.py:1: {IGNORED}\n"
        "  b.py:1: an inline `# mypy:` comment sets options for its file\n"
        f"  b.py:2: {IGNORED}\n",
    )
    assert typed.asked() == [["", *ASKED, "python3", "a.py", "b.py", "c.py"]]


def test_a_clash_is_red_by_name_after_the_seams(typed: Typed) -> None:
    """Two roots each holding helper.py: named, and mypy never asked."""
    files = {"a/helper.py": "X = 1  # type: ignore\n", "b/helper.py": "X = 2\n"}
    assert typed(files) == Run(
        1,
        "",
        f"{TASK}: these lower the org's level for their own file:\n"
        f"  a/helper.py:1: {IGNORED}\n"
        f"{TASK}: these tracked files would be one module, so an import"
        " of that name reaches only one of them:\n"
        "  helper: a/helper, b/helper\n"
        f"{TASK}: rename one of each pair above so every module name is"
        " one file's\n",
    )
    assert typed.asked() == []


def test_two_files_that_are_one_module_raise_two_refusals() -> None:
    """The clash and its remedy, one group of two, in the order written."""
    with pytest.RaisesGroup(findings.RefusedError, findings.RefusedError) as raised:
        python_types.import_roots(["a/helper.py", "b/helper.py"])
    assert raised.value.message == "two tracked files would be one module"
    said = [
        (str(each), each.detail, each.status)
        for each in raised.value.exceptions
        if isinstance(each, findings.RefusedError)
    ]
    assert said == [
        (
            (
                "these tracked files would be one module,"
                " so an import of that name reaches only one of them:"
            ),
            ("helper: a/helper, b/helper",),
            1,
        ),
        ("rename one of each pair above so every module name is one file's", (), 1),
    ]


def seams(text: str, tmp_path: Path) -> list[tuple[int, str]]:
    """Name the seams in one planted `a.py`, in process (#1697).

    Returns:
        Its (line, reason) pairs.

    """
    (tmp_path / "a.py").write_text(text)
    return python_types_seams.findings(tmp_path / "a.py")


# The seams and the roots, called in the test process (#1697).
@pytest.mark.parametrize(
    ("text", "found"),
    [
        pytest.param("# type: ignore\nX: int = 1\n", [(1, IGNORED)], id="bare"),
        pytest.param("f(1)  # type: ignore[arg-type]\n", [(1, IGNORED)], id="coded"),
        pytest.param(
            "# mypy: ignore-errors\nX: int = 1\n",
            [(1, "an inline `# mypy:` comment sets options for its file")],
            id="inline config",
        ),
        pytest.param(
            "import typing\n\n\n@typing.no_type_check\ndef f(x):\n    return x\n",
            [(4, "`no_type_check` skips type checking")],
            id="no_type_check",
        ),
        pytest.param(
            "from typing import no_type_check\n\n\n@no_type_check\ndef f(x):\n"
            "    return x\n",
            [
                (1, "`no_type_check` skips type checking"),
                (4, "`no_type_check` skips type checking"),
            ],
            id="no_type_check imported and bare",
        ),
        pytest.param(
            'S = "# type: ignore  # mypy: ignore-errors  no_type_check"\n',
            [],
            id="in a string",
        ),
        pytest.param("X = (\n", [(0, "cannot be read: TokenError")], id="unreadable"),
    ],
)
def test_each_seam_is_named(
    text: str, found: list[tuple[int, str]], tmp_path: Path
) -> None:
    """Each seam's line and reason; a marker in a string is none."""
    assert found == seams(text, tmp_path)


def test_the_roots_are_derived() -> None:
    """Each file's root; the top is mypy's base, and no root is the belt's."""
    assert python_roots.roots(["top.py", "a/helper.py"]) == (["a"], [])


def test_two_files_that_are_one_module_are_a_clash() -> None:
    """Two roots each holding helper.py: a clash, by module name."""
    _found, clashes = python_roots.roots(["a/helper.py", "b/helper.py"])
    assert clashes == ["helper: a/helper, b/helper"]


def including(belt: Path, text: str) -> Path:
    """Plant a belt whose one included file holds `text`.

    Returns:
        That file.

    """
    path = belt / "include" / "base.toml"
    path.parent.mkdir()
    path.write_text(text)
    return path


@pytest.mark.parametrize(
    ("config", "where"),
    [
        pytest.param("tools = 1\n", "tools is not an object", id="no tools"),
        pytest.param(
            "[tools]\n", '[tools] "pipx:mypy" is not a string', id="no mypy pin"
        ),
    ],
)
def test_a_belt_config_with_no_mypy_pin_is_refused_by_where(
    tmp_path: Path, config: str, where: str
) -> None:
    """The pin is read from the file a repository includes, by its place."""
    including(tmp_path, config)
    with pytest.raises(decoded.UndecodableError) as refused:
        python_types.pinned(tmp_path)
    assert str(refused.value) == where


def test_a_belt_config_that_does_not_decode_carries_its_file(tmp_path: Path) -> None:
    """The included file is the subject (#3116)."""
    path = including(tmp_path, "[tools")
    with pytest.raises(decoded.UndecodableError) as caught:
        python_types.pinned(tmp_path)
    assert (caught.value.subject, str(caught.value)) == (
        str(path),
        "Expected ']' at the end of a table declaration (at end of document)",
    )


def test_the_pin_is_the_belt_config_s_mypy(tmp_path: Path) -> None:
    """The version `pipx:mypy` is pinned at."""
    including(tmp_path, '[tools]\n"pipx:mypy" = "1.2.3"\n')
    assert python_types.pinned(tmp_path) == "1.2.3"


def test_a_version_that_is_not_utf8_is_refused_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """The belt reads an answer from it, so nothing of it is guessed (#3658)."""
    store.plant(tmp_path / "mypy", "#!/bin/sh\nprintf 'mypy 1.0 \\377\\n'\n")
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    with pytest.raises(
        findings.RefusedError,
        match=r"^`mypy --version` printed text that is not UTF-8: byte 9 ",
    ):
        python_types.running()


def test_output_that_is_not_utf8_is_shown_escaped(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Mypy's findings are never lost to their encoding (#3658)."""
    store.plant(tmp_path / "mypy", "#!/bin/sh\nprintf 'a.py:1: \\377\\n'\n")
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    python_types.check(tmp_path / "mypy.ini", "python3", ["a.py"], "")
    assert capfd.readouterr() == ("a.py:1: \\xff\n", "")
