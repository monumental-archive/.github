"""Rows for coverage_run.py: the run, the sweep, the Rust environment (#1667, #1653).

The run's rows stand a `ps` first on PATH that lists a planted ancestry.
The sweep's rows plant run directories beside one another; the Rust
rows call `rust_env` with a stand-in cargo and rustc first on PATH, the
cargo answering as cargo-llvm-cov 0.9.1 does.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import coverage_run, findings, pinned
from tests.support import shared as support
from tests.support import standins
from tests.support.processes import dead_pid

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Callable


TASK = "coverage:check"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the reading task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


@pytest.fixture
def ancestry(
    tmp_path: Path, store: standins.Store, monkeypatch: pytest.MonkeyPatch
) -> Callable[[list[str]], None]:
    """Give a row the way to say which processes it runs under.

    Returns:
        A function that takes the commands above this process, the
        nearest first, as pids 100, 101 and so on.

    """

    def above(commands: list[str]) -> None:
        pids = [os.getpid(), *range(100, 100 + len(commands)), 1]
        names = ["python3", *commands, "/sbin/launchd"]
        rows = zip(pids, [*pids[1:], 0], names, strict=True)
        listed = "\n".join(f"{pid:>5} {up:>5} {name}" for pid, up, name in rows)
        store.plant(tmp_path / "bin" / "ps", f"#!/bin/sh\ncat <<'E'\n{listed}\nE\n")
        monkeypatch.setenv("PATH", str(tmp_path / "bin") + os.pathsep + "/bin:/usr/bin")

    return above


def test_a_nested_mise_measures_into_the_first_ones_run(
    ancestry: Callable[[list[str]], None],
) -> None:
    """`mise run belt` inside `test`: the run is `mise run ci`'s (#3459)."""
    ancestry(["bash", "mise", "bash", "/opt/my tools/mise", "-zsh"])
    named = coverage_run.directory({})
    ancestry(["/opt/my tools/mise", "-zsh"])
    above = coverage_run.outermost_mise()
    assert named is not None
    assert (Path(named).name, above) == ("org-coverage-103", 100)
    assert Path(named).parent == Path(tempfile.gettempdir())


@pytest.mark.parametrize(
    ("env", "measures"),
    [
        ({}, True),
        ({"ORG_GATE_PLATFORM": "linux-x64"}, True),
        ({"ORG_GATE_PLATFORM": "linux-arm64"}, False),
        ({"ORG_GATE_PLATFORM": "windows-x64"}, False),
    ],
    ids=["no platform", "linux-x64", "linux-arm64", "windows-x64"],
)
def test_one_platform_measures(env: dict[str, str], *, measures: bool) -> None:
    """Linux x64's rows, and a run no gate row names a platform for (#3952)."""
    assert coverage_run.measures(env) is measures


@pytest.fixture
def listing(
    tmp_path: Path, store: standins.Store, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str], None]:
    """Give a row the way to say what `ps` prints.

    Returns:
        A function that takes the text.

    """

    def printed(text: str) -> None:
        store.plant(tmp_path / "bin" / "ps", f"#!/bin/sh\ncat <<'E'\n{text}\nE\n")
        monkeypatch.setenv("PATH", str(tmp_path / "bin") + os.pathsep + "/bin:/usr/bin")

    return printed


def test_a_process_with_no_name_is_one_all_the_same(
    listing: Callable[[str], None],
) -> None:
    """A command can blank its own name: the climb goes through it (#3662)."""
    listing(f"{os.getpid()} 100 \n100 101 mise\n101 0 init")
    assert coverage_run.outermost_mise() == 100


def test_a_parent_that_is_its_own_child_ends_the_climb(
    listing: Callable[[str], None],
) -> None:
    """A pid used again while ps reads: each process is passed once (#3662)."""
    listing(f"{os.getpid()} 100 sh\n100 101 mise\n101 100 bash")
    assert coverage_run.outermost_mise() == 100


def test_a_line_that_is_no_process_is_refused_by_name(
    listing: Callable[[str], None],
) -> None:
    """What ps printed, quoted, with the same remedy (#3662)."""
    listing("PID PPID COMM")
    with pytest.raises(findings.RefusedError) as refused:
        coverage_run.outermost_mise()
    assert str(refused.value) == (
        "ps cannot say which mise this runs under: 'PID PPID COMM' is no process"
    )
    remedy = "name the run's directory in ORG_COVERAGE_RUN, or install ps"
    assert refused.value.detail == (remedy,)


def test_an_export_over_two_lines_comes_whole() -> None:
    """As a shell reads it, and a word that sets nothing is none (#3662)."""
    printed = b"export A='one\ntwo'\nexport B=/t/b\nunset C\n"
    assert coverage_run.exports(printed) == {"A": "one\ntwo", "B": "/t/b"}


@pytest.mark.parametrize(
    ("printed", "why"),
    [
        (b"export A='/t\n", "No closing quotation"),
        (b"export A=/\xff\n", "not UTF-8: byte 10 cannot be decoded"),
    ],
)
def test_exports_no_shell_reads_are_refused(printed: bytes, why: str) -> None:
    """The reader's reason, never a traceback (#3662)."""
    with pytest.raises(findings.RefusedError) as refused:
        coverage_run.exports(printed)
    assert str(refused.value) == (
        f"cargo llvm-cov show-env printed what no shell reads: {why}"
    )


def test_a_directory_named_for_the_run_stands(
    ancestry: Callable[[list[str]], None],
) -> None:
    """The gate's jobs name one, and `measured` hands it to every child."""
    ancestry(["mise"])
    assert coverage_run.directory({"ORG_COVERAGE_RUN": "/kept"}) == "/kept"


def test_outside_mise_there_is_no_run(ancestry: Callable[[list[str]], None]) -> None:
    """No mise above, and one that only ends in the name is none."""
    ancestry(["bash", "not-mise", "/usr/local/bin/misery"])
    assert coverage_run.directory({"ORG_COVERAGE_RUN": ""}) is None


@pytest.mark.parametrize("fails", [True, False], ids=["it fails", "it is absent"])
def test_a_ps_that_cannot_answer_is_refused_by_name(
    tmp_path: Path,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
    *,
    fails: bool,
) -> None:
    """Never read as no mise above: the run would go unmeasured, and green."""
    bins = tmp_path / "bin"
    bins.mkdir()
    if fails:
        store.plant(bins / "ps", "#!/bin/sh\nexit 3\n")
    monkeypatch.setenv("PATH", str(bins))
    with pytest.raises(findings.RefusedError) as refused:
        coverage_run.outermost_mise()
    assert str(refused.value).startswith("ps cannot say which mise this runs under: ")
    remedy = "name the run's directory in ORG_COVERAGE_RUN, or install ps"
    assert refused.value.detail == (remedy,)


def test_a_dead_run_goes_and_a_live_one_stays(
    tmp_path: Path, alive: subprocess.Popen[bytes]
) -> None:
    """Siblings by shape: a dead pid's goes, a live pid's and this run's stay."""
    dead = tmp_path / f"org-coverage-{dead_pid()}"
    live = tmp_path / f"org-coverage-{alive.pid}"
    this = tmp_path / f"org-coverage-{dead_pid()}"
    other = tmp_path / "org-coverage-x"
    for one in (dead, live, this, other):
        (one / "python").mkdir(parents=True)
    coverage_run.sweep(str(this))
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([
        live.name,
        this.name,
        other.name,
    ])


def test_a_run_named_another_way_sweeps_nothing(tmp_path: Path) -> None:
    """A run directory not of the shape: nothing beside it is touched."""
    dead = tmp_path / f"org-coverage-{dead_pid()}"
    dead.mkdir()
    coverage_run.sweep(str(tmp_path / "gate-run"))
    coverage_run.sweep("")
    assert dead.exists()


def test_a_run_that_cannot_be_removed_is_passed_over(tmp_path: Path) -> None:
    """A dead run holding what cannot be deleted: the sweep goes on."""
    stuck = tmp_path / f"org-coverage-{dead_pid()}"
    dead = tmp_path / f"org-coverage-{dead_pid()}"
    this = tmp_path / f"org-coverage-{dead_pid()}"
    for one in (stuck, dead, this):
        (one / "python").mkdir(parents=True)
    (stuck / "python" / "data").write_text("")
    (stuck / "python").chmod(0o500)
    try:
        coverage_run.sweep(str(this))
    finally:
        (stuck / "python").chmod(0o700)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([
        stuck.name,
        this.name,
    ])


# The Rust environment, cargo's answers told by the row.
CARGO = """#!/bin/sh
case "$1 ${2:-}" in
  "metadata --no-deps")
    [ -n "${STUB_METADATA_FAILS:-}" ] && exit 101
    printf '%s\\n' "${STUB_METADATA}"
    ;;
  "llvm-cov show-env")
    [ -n "${STUB_SHOW_ENV_FAILS:-}" ] && exit 101
    echo "export LLVM_PROFILE_FILE='${CARGO_TARGET_DIR}/a b-%p.profraw'"
    echo "RUSTFLAGS=\\"-C instrument-coverage --cfg=coverage\\""
    echo ""
    ;;
esac
"""


@pytest.fixture
def stubs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    rustc: support.Rustc,
    store: standins.Store,
) -> Path:
    """Put the stand-in cargo and rustc first on PATH.

    Returns:
        Their directory.

    """
    store.toolchain(tmp_path / "cargo", CARGO)
    rustc(tmp_path)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("RUSTUP_TOOLCHAIN", "stable")
    monkeypatch.setenv("STUB_METADATA", '{"target_directory": "/t/target"}')
    return tmp_path


def refused(subject: str = "") -> tuple[str, int]:
    """Ask for the environment, which the row's cargo or rustc refuses.

    Returns:
        The finding as it is written, and the status it ends with.

    """
    with pytest.raises(findings.RefusedError) as raised:
        coverage_run.rust_env(subject=subject)
    return raised.value.said(), raised.value.status


@pytest.mark.usefixtures("stubs")
def test_the_target_directory_comes_first_then_show_env() -> None:
    """In the order the mechanism needs, each value as the shell reads it."""
    target = f"/t/target/llvm-cov-target-{support.stand_in_digest()}/target"
    assert list(coverage_run.rust_env().items()) == [
        ("CARGO_TARGET_DIR", target),
        ("LLVM_PROFILE_FILE", f"{target}/a b-%p.profraw"),
        ("RUSTFLAGS", "-C instrument-coverage --cfg=coverage"),
    ]


@pytest.mark.usefixtures("stubs")
def test_the_build_names_files_from_the_workspace_root() -> None:
    """The environment every measured build takes asks for the remap (#3372)."""
    assert pinned.spelled(coverage_run.show_env()) == (
        "cargo llvm-cov show-env --sh --remap-path-prefix"
    )


@pytest.mark.parametrize(
    "tool",
    [["cargo", "llvm-cov"], ["cargo-llvm-cov", "llvm-cov"]],
    ids=["through cargo", "the plugin"],
)
def test_a_report_names_files_as_its_build_does(tool: list[str]) -> None:
    """The switch follows `report`, however the tool is started (#3372)."""
    assert coverage_run.report(tool) == [*tool, "report", "--remap-path-prefix"]


@pytest.mark.usefixtures("stubs")
def test_a_failing_show_env_is_refused_with_its_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cargo's own failure: the command named, its status kept."""
    monkeypatch.setenv("STUB_SHOW_ENV_FAILS", "1")
    assert refused() == (
        (
            f"{TASK}: cargo llvm-cov show-env --sh --remap-path-prefix exited"
            f" {support.CARGO_FAILED}"
        ),
        support.CARGO_FAILED,
    )


@pytest.mark.usefixtures("stubs")
def test_a_failing_workspace_read_is_raised_with_its_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cargo's status rides the refusal to the launcher (#2444)."""
    monkeypatch.setenv("STUB_METADATA_FAILS", "1")
    assert refused() == (
        f"{TASK}: {support.METADATA} exited {support.CARGO_FAILED}",
        support.CARGO_FAILED,
    )


@pytest.mark.usefixtures("stubs")
def test_a_metadata_that_is_no_object_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    """A metadata answer that is not an object: the read's refusal and 1."""
    monkeypatch.setenv("STUB_METADATA", "[]")
    assert refused() == (f"{TASK}: cargo metadata is not a JSON object", 1)


@pytest.mark.usefixtures("stubs")
@pytest.mark.parametrize(
    ("metadata", "said"),
    [
        (
            '{"target_directory": 7}',
            "cargo metadata's target_directory is not a string",
        ),
        ("{}", "cargo metadata's target_directory is not a string"),
        (
            '{"target_directory": "/t\\u0000"}',
            "cargo metadata's target_directory is not a path",
        ),
        (
            '{"target_directory": ""}',
            "cargo metadata named no target_directory — nowhere to measure Rust into",
        ),
    ],
    ids=["number", "absent", "a NUL", "empty"],
)
def test_a_target_directory_that_is_no_path_is_refused(
    metadata: str, said: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refused under the subject the caller names (#2675).

    Not a string, by the reader's reason (#1676), or empty.
    """
    monkeypatch.setenv("STUB_METADATA", metadata)
    assert refused("rust") == (f"{TASK}: rust: {said}", 1)


@pytest.mark.usefixtures("stubs")
def test_a_caller_that_names_no_subject_gets_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`measured` names none: the refusal begins with the task alone."""
    monkeypatch.setenv("STUB_METADATA", '{"target_directory": ""}')
    with pytest.raises(findings.RefusedError) as raised:
        coverage_run.rust_env()
    assert not raised.value.subject


def test_no_cargo_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No mise to name a cargo: red, naming it."""
    monkeypatch.setenv("PATH", str(tmp_path))
    assert refused() == (f"{TASK}: {standins.unasked('cargo')}", 1)


def test_no_rustc_is_named(stubs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A cargo with no rustc beside it: the digest's reason, by name."""
    (stubs / "rustc").unlink()
    monkeypatch.setenv("PATH", str(stubs))
    assert refused() == (standins.refused(TASK, "rustc").removesuffix("\n"), 1)


def test_a_rustc_that_cannot_start_is_named(
    stubs: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """A rustc whose interpreter is gone: the system's reason, by name."""
    store.toolchain(stubs / "rustc", f"#!{stubs}/gone\n")
    monkeypatch.setenv("PATH", str(stubs))
    said = f"{TASK}: [Errno 2] No such file or directory: '{stubs}/rustc'"
    assert refused() == (said, 1)
