"""`belt python-properties` running real properties (#1332, #2706).

Each row calls the command in this process, as its task does, in a
planted git tree, and the command starts `belt property-runner` on the
belt's pytest environment (#2191, #2498): a child of the belt, so the
rows are the repository's. The environment is the real one, built with
the uv found on PATH, as the gate finds it: a stub could not print
Hypothesis's own falsifying example, which is what a failing row exists
to assert. The command's own decisions, over a stand-in environment,
are tests/unit/test_python_properties.py's.

This file never imports Hypothesis: it runs the environment's
interpreter as a subprocess, so the ordinary suite stays runnable on
an interpreter with nothing installed.

Each row asserts the message, not just the exit status: a planted row
scored on exit alone can pass for the wrong reason.
"""

import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pytest

from belt import decoded, launcher, python_properties, shard, workflow_yaml
from tests.repo import support as repo_support
from tests.support import shared as support

# The processes the run fans out over when it is handed four files.
WORKERS = 4

CANON = repo_support.CANON
GIT = support.tool("git")
PYTHON = support.tool("python3")

GATE = "test:python-properties"
AUDIT = "audit:python-properties"
PROFILES = {GATE: "gate", AUDIT: "audit"}
# The budget of the audit's guided pass (#3671), where a row is about the
# random run: long enough to start the fuzzer and end it.
GUIDED_SECONDS = "2"
# And where it has to reach the test: HypoFuzz collects twice, once in each
# process it starts, before its first input.
SEARCHES = "30"

HOLDS = """\
from hypothesis import strategies as st
from hypothesis import given


@given(st.integers())
def test_double_is_even(n):
    assert (2 * n) % 2 == 0
"""

FAILS = """\
from hypothesis import strategies as st
from hypothesis import given


@given(st.integers(min_value=0))
def test_small(n):
    assert n < 10
"""

# A property that holds until HypoFuzz runs it, and fails for 10 ever after.
FAILS_ONCE_FUZZED = """\
from pathlib import Path
from hypothesis import given, strategies as st
from hypothesis.extra.hypofuzz import in_hypofuzz_run

FUZZED = Path(__file__).parent.parent / "fuzzed"


@given(st.integers(min_value=0))
def test_small(n):
    if in_hypofuzz_run():
        FUZZED.touch()
    assert n < 10 or not FUZZED.exists()
"""

NO_PROPERTY = """\
def test_plain():
    assert True
"""

OWN_BOUNDS = """\
from hypothesis import given, settings, strategies as st


@settings(max_examples=3)
@given(st.integers())
def test_few(n):
    assert isinstance(n, int)
"""

# Every inherited GIT_* goes (#857): under the pre-push hook git exports
# GIT_DIR and friends, and `git init` / `git add` would then write the
# REAL repository's index instead of the planted one. Measured here:
# the first push of this file staged the deletion of every tracked file.
GIT_ISOLATED = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


def plant(root: Path, files: dict[str, str], *, env: support.Env) -> None:
    """Make `root` a git tree tracking `files`."""
    subprocess.run(
        ["git", "init", "-q", str(root)], check=True, env=env(**GIT_ISOLATED)
    )
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    if files:
        subprocess.run(
            ["git", "-C", str(root), "add", "-A"], check=True, env=env(**GIT_ISOLATED)
        )


def porcelain(root: Path, *, env: support.Env) -> str:
    """Read a planted tree's status, ignored files included.

    Returns:
        `git status --porcelain --ignored`'s output.

    """
    return subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain", "--ignored"],
        env=env(**GIT_ISOLATED),
        capture_output=True,
        text=True,
        check=True,
    ).stdout


@dataclass(frozen=True)
class Done:
    """One call's outcome: the status, and what was printed."""

    returncode: int
    stdout: str
    stderr: str


class Run(Protocol):
    """The `run` fixture's caller."""

    def __call__(
        self,
        task: str,
        files: dict[str, str],
        *,
        tool_dir: str | None,
        env: dict[str, str] | None = None,
    ) -> Done:
        """Call the task's command in a planted tree."""
        ...


@pytest.fixture
def run(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Run:
    """Give a row the task's command, called in this process in a planted tree.

    Returns:
        A caller: `run(task, files, tool_dir=..., env=...)`, where
        `tool_dir` is put first on a PATH of python3, git and the
        system's, and `env` is set over it; ended as the launcher ends
        a command.

    """
    make_env = env

    def call(
        task: str,
        files: dict[str, str],
        *,
        tool_dir: str | None,
        env: dict[str, str] | None = None,
    ) -> Done:
        scratch = Path(tempfile.mkdtemp(dir=tmp_path))
        root = scratch / "repo"
        plant(root, files, env=make_env)
        path = [str(Path(PYTHON).parent), str(Path(GIT).parent), "/usr/bin", "/bin"]
        if tool_dir:
            path.insert(0, tool_dir)
        environ = {
            "PATH": os.pathsep.join(path),
            "HOME": str(scratch),
            "MISE_TASK_NAME": task,
            "FUZZ_SECONDS": GUIDED_SECONDS,
        }
        for name, value in (environ | (env or {})).items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(root)
        planted = porcelain(root, env=make_env)
        status = launcher.ended(lambda: python_properties.main([PROFILES[task]]))
        out, err = capfd.readouterr()
        # The tree as planted, whatever the run decided: nothing written
        # into it, ignored or not (Hypothesis's `.hypothesis`, pytest's
        # cache).
        left = porcelain(root, env=make_env)
        assert left == planted, f"the task wrote into the tree:\n{left}"
        return Done(status, out, err)

    return call


def real_tool_dir() -> str:
    """Name the directory holding the belt's uv, which builds the environment.

    Returns:
        The directory, which the row puts on PATH.

    """
    return str(Path(support.tool("uv")).parent)


# Rows that run a property on the belt's Hypothesis.
def test_a_passing_file_holds(run: Run) -> None:
    """One property that holds: exit 0, the test and the count."""
    done = run(GATE, {"pkg/prop_ok.py": HOLDS}, tool_dir=real_tool_dir())
    assert done.returncode == 0, done.stderr
    assert "1 passed" in done.stdout
    assert done.stdout.endswith("test:python-properties: 1 file(s) held\n")


def test_a_failing_property_is_red_with_its_example(run: Run) -> None:
    """A property that fails: red, the shrunk example printed."""
    done = run(GATE, {"prop_bad.py": FAILS}, tool_dir=real_tool_dir())
    assert done.returncode == 1
    assert "FAILED prop_bad.py::test_small - assert 10 < 10\n" in done.stdout
    assert "Failing test case: test_small(" in done.stdout
    assert "    n=10,\n" in done.stdout
    assert done.stderr == ("test:python-properties: pytest exited 1; failures above\n")


def test_a_file_with_no_property_is_refused(run: Run) -> None:
    """A prop_*.py holding no @given test: red, named."""
    done = run(GATE, {"prop_none.py": NO_PROPERTY}, tool_dir=real_tool_dir())
    assert done.returncode == 1
    assert (
        "test:python-properties: prop_none.py: holds no Hypothesis test (no @given)"
    ) in done.stderr


def test_a_test_restating_a_bound_is_refused(run: Run) -> None:
    """@settings(max_examples=…) on a test: red, the bound named."""
    done = run(GATE, {"prop_own.py": OWN_BOUNDS}, tool_dir=real_tool_dir())
    assert done.returncode == 1
    assert (
        "test:python-properties: prop_own.py::test_few sets its own bounds"
        " (max_examples=3); the belt's profile owns them"
    ) in done.stderr


def test_the_audit_prints_its_seed_and_honours_a_given_one(run: Run) -> None:
    """ORG_PROPERTY_SEED reproduces a run; the seed comes first."""
    done = run(
        AUDIT,
        {"prop_bad.py": FAILS},
        tool_dir=real_tool_dir(),
        env={"ORG_PROPERTY_SEED": "7"},
    )
    assert done.returncode == 1
    assert done.stdout.startswith(
        "audit:python-properties: seed 7 (reproduce: ORG_PROPERTY_SEED=7)\n"
    ), done.stdout
    assert "    n=10,\n" in done.stdout
    assert (
        "audit:python-properties: seed 7 — commit each falsifying example above"
        " as an @example row with its fix"
    ) in done.stderr


SHARD_FILES = {"a/prop_one.py": HOLDS, "b/prop_two.py": HOLDS, "prop_three.py": HOLDS}


# ORG_SHARD=k/n runs one shard of the files, dealt longest first by the
# times the default branch kept (#1631, #2160, #2664).
def test_a_shard_runs_its_dealt_files(run: Run, tmp_path: Path) -> None:
    """prop_three.py took longest: 2/2 is the other two, named, then run."""
    times = tmp_path / "times.json"
    stored = {"a/prop_one.py": 1.0, "b/prop_two.py": 1.0, "prop_three.py": 10.0}
    kept: dict[str, dict[str, float]] = {"test:python-properties": stored}
    times.write_text(json.dumps(kept))
    done = run(
        GATE,
        SHARD_FILES,
        tool_dir=real_tool_dir(),
        env={
            "ORG_SHARD": "2/2",
            "ORG_SHARD_TASK": "test:python-properties",
            "ORG_SHARD_TIMES": str(times),
        },
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("test:python-properties: shard 2/2, 2 of 3 file(s)\n")
    assert "a/prop_one.py: 1\nb/prop_two.py: 1\n" in done.stdout
    assert "2 passed" in done.stdout
    assert done.stdout.endswith("test:python-properties: 2 file(s) held\n")


@pytest.mark.parametrize("spec", ["3/2", "0/8", "x/8", "1/0", "\u00b2/8"])
def test_a_malformed_shard_is_refused_by_name(spec: str, run: Run) -> None:
    """A k above n, a zero, or not digits: exit 2, the value named."""
    done = run(GATE, SHARD_FILES, tool_dir=real_tool_dir(), env={"ORG_SHARD": spec})
    assert done.returncode == support.USAGE
    assert (
        f"test:python-properties: ORG_SHARD={spec!r} is not a shard (k/n, 1 <= k <= n)"
    ) in done.stderr


def test_two_shards_run_every_file_once(run: Run) -> None:
    """1/2 and 2/2, run for real, report every file once between them."""
    with tempfile.TemporaryDirectory() as reports:
        for spec in ("1/2", "2/2"):
            done = run(
                GATE,
                SHARD_FILES,
                tool_dir=real_tool_dir(),
                env={
                    "ORG_SHARD": spec,
                    "ORG_SHARD_TASK": "test:python-properties",
                    "ORG_SHARD_REPORTS": reports,
                },
            )
            assert done.returncode == 0, done.stderr
        got = shard.load(Path(reports))
        ran = sorted(
            decoded.as_str(r, "ran")
            for d in got
            for r in decoded.as_array(d["ran"], "ran")
        )
        want: list[str] = sorted(SHARD_FILES)
        assert want == ran
        none: list[str] = []
        assert none == shard.union(got, {"test:python-properties": 2})


def test_an_empty_shard_says_so_and_passes(run: Run) -> None:
    """More shards than files: the empty one is named and exits 0."""
    done = run(GATE, SHARD_FILES, tool_dir=real_tool_dir(), env={"ORG_SHARD": "8/8"})
    assert done.returncode == 0, done.stderr
    assert (
        done.stdout
        == "test:python-properties: shard 8/8 holds none of the 3 file(s), skipped\n"
    )


def test_the_audit_times_its_slowest_tests(run: Run) -> None:
    """The audit prints pytest's ten slowest, so its bound is measured (#1631)."""
    done = run(
        AUDIT,
        {"prop_ok.py": HOLDS},
        tool_dir=real_tool_dir(),
        env={"ORG_PROPERTY_SEED": "7", "FUZZ_SECONDS": SEARCHES},
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "slowest 10 durations" in done.stdout
    assert "audit:python-properties: 1 file(s) held\n" in done.stdout
    assert " to fuzz 1 test\n" in done.stdout
    assert done.stdout.endswith(
        "audit:python-properties: guided pass ran its 30s, no failing input saved\n"
    )


def test_an_input_only_the_guided_pass_found_is_red(run: Run) -> None:
    """The random run holds, HypoFuzz saves an input, and the replay prints it."""
    done = run(
        AUDIT,
        {"prop_late.py": FAILS_ONCE_FUZZED},
        tool_dir=real_tool_dir(),
        env={"FUZZ_SECONDS": SEARCHES},
    )
    assert done.returncode == 1, done.stdout + done.stderr
    held, replayed = done.stdout.split("replaying what the guided pass saved\n")
    assert "audit:python-properties: 1 file(s) held\n" in held
    assert " to fuzz 1 test\n" in held
    assert "    n=10,\n" in replayed
    assert done.stderr == (
        "audit:python-properties: the guided pass's replay exited 1 — commit each"
        " falsifying example above as an @example row with its fix\n"
    )


# A property file whose test meets its siblings' before its first
# example, once per process, and leaves its process's pid in the
# directory PLANT_MEET names, so a row can tell one process from four.
# It waits until PLANT_PARTIES pid files are there. Run in turn, the
# first can never meet the rest: past PLANT_CEILING seconds it fails,
# and marks the rendezvous broken so the files after it fail at once.
# The outcome is kept, so every example of a test meets the same one.
# Four files finishing at all proves they ran at once; no clock decides
# the verdict.
CEILING = 60
# The words a planted refusal carries (#2675).
PLANTED = "planted refusal"

MEETS = f"""\
import os
import time
from pathlib import Path
from hypothesis import strategies as st
from hypothesis import given

OUTCOME = []


def meet():
    if OUTCOME:
        if OUTCOME[0]:
            raise RuntimeError(OUTCOME[0])
        return
    meet = Path(os.environ["PLANT_MEET"])
    parties = int(os.environ["PLANT_PARTIES"])
    ceiling = float(os.environ.get("PLANT_CEILING", "{CEILING}"))
    (meet / str(os.getpid())).touch()
    began = time.monotonic()
    while True:
        if (meet / "broken").exists():
            OUTCOME.append("rendezvous broken")
            raise RuntimeError(OUTCOME[0])
        met = sum(1 for p in meet.iterdir() if p.name.isdecimal())
        if met >= parties:
            OUTCOME.append("")
            return
        if time.monotonic() - began > ceiling:
            (meet / "broken").touch()
            OUTCOME.append(
                f"rendezvous timed out: {{met}} of {{parties}} after {{ceiling:g}} s"
            )
            raise RuntimeError(OUTCOME[0])
        time.sleep(0.01)


@given(st.integers())
def test_double_is_even(n):
    meet()
    assert (2 * n) % 2 == 0
"""
FOUR = {f"{d}/prop_{d}.py": MEETS for d in "abcd"}


def pids(meet: dict[str, str]) -> set[str]:
    """Read the processes the MEETS tests ran in.

    Returns:
        Each distinct pid left in the rendezvous directory.

    """
    where = Path(meet["PLANT_MEET"])
    return {p.name for p in where.iterdir() if p.name.isdecimal()}


class FanOut:
    """No shard named: the runner fans out over its own shards (#1741)."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def meet(self, parties: int, **env: str) -> dict[str, str]:
        """Name a fresh rendezvous for `parties` files.

        Returns:
            The environment the MEETS files read, plus `env`.

        """
        scratch = tempfile.mkdtemp(dir=self.tmp)
        return {"PLANT_MEET": scratch, "PLANT_PARTIES": str(parties)} | env


@pytest.fixture
def fan_out(tmp_path: Path) -> FanOut:
    """Give each row its own FanOut.

    Returns:
        The row's FanOut.

    """
    return FanOut(tmp_path)


def test_four_files_run_side_by_side(fan_out: FanOut, run: Run) -> None:
    """Four files that wait for each other all finish, in four workers."""
    meet = fan_out.meet(WORKERS, ORG_TEST_WORKERS="8")
    done = run(GATE, FOUR, tool_dir=real_tool_dir(), env=meet)
    assert done.returncode == 0, done.stdout + done.stderr
    assert len(pids(meet)) == WORKERS, done.stdout
    assert "4 passed" in done.stdout
    assert done.stdout.endswith("test:python-properties: 4 file(s) held\n")


def test_files_run_in_turn_never_meet(fan_out: FanOut, run: Run) -> None:
    """ORG_TEST_WORKERS=1 over files that wait for four: the ceiling fails it."""
    meet = fan_out.meet(4, ORG_TEST_WORKERS="1", PLANT_CEILING="2")
    done = run(GATE, FOUR, tool_dir=real_tool_dir(), env=meet)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "RuntimeError: rendezvous timed out: 1 of 4 after 2 s" in done.stdout
    assert "4 failed" in done.stdout
    assert len(pids(meet)) == 1, done.stdout


def test_one_worker_runs_every_file_in_one_worker_process(
    fan_out: FanOut, run: Run
) -> None:
    """ORG_TEST_WORKERS=1: one pid, every file held."""
    meet = fan_out.meet(1, ORG_TEST_WORKERS="1")
    done = run(GATE, FOUR, tool_dir=real_tool_dir(), env=meet)
    assert done.returncode == 0, done.stdout + done.stderr
    assert len(pids(meet)) == 1, done.stdout
    assert done.stdout.endswith("test:python-properties: 4 file(s) held\n")


def test_a_named_shard_runs_on_one_worker(fan_out: FanOut, run: Run) -> None:
    """ORG_SHARD=1/2 with workers to spare: one worker, its two files."""
    meet = fan_out.meet(1, ORG_TEST_WORKERS="8", ORG_SHARD="1/2")
    done = run(GATE, FOUR, tool_dir=real_tool_dir(), env=meet)
    assert done.returncode == 0, done.stdout + done.stderr
    assert len(pids(meet)) == 1, done.stdout
    assert done.stdout.startswith("test:python-properties: shard 1/2, 2 of 4 file(s)\n")
    assert "2 passed" in done.stdout
    assert done.stdout.endswith("test:python-properties: 2 file(s) held\n")


def test_one_of_one_is_the_whole_run(fan_out: FanOut, run: Run) -> None:
    """ORG_SHARD=1/1, a split row's unsharded task: it fans out as unset."""
    meet = fan_out.meet(WORKERS, ORG_TEST_WORKERS="8", ORG_SHARD="1/1")
    done = run(GATE, FOUR, tool_dir=real_tool_dir(), env=meet)
    assert done.returncode == 0, done.stdout + done.stderr
    assert len(pids(meet)) == WORKERS, done.stdout


# The property job is sharded, its legs on one seed (#1631).
def test_the_job_carries_planned_shards_and_one_seed() -> None:
    """The plan's shards as k/n, and the seed one job draws.

    One job since #1858: the canon runs the consumers' workflow
    through self-deep-tests.yml rather than a copy of the job. The
    count is the plan's since #2160: the repository's GATE_SHARDS,
    else the canon's default.
    """
    path = CANON / ".github" / "workflows" / "repo-deep-tests.yml"
    jobs = workflow_yaml.jobs(workflow_yaml.document(path))
    job = jobs["python-properties"]
    strategy = decoded.as_object(job["strategy"], "strategy")
    matrix = decoded.as_object(strategy["matrix"], "matrix")
    assert matrix["shard"] == "${{ fromJSON(needs.applies.outputs.python-shards) }}"
    env = {
        k: v
        for scope in (job, *workflow_yaml.steps(job))
        for k, v in decoded.as_object(scope.get("env") or {}, "env").items()
    }
    assert env["ORG_SHARD"] == (
        "${{ matrix.shard }}/${{ needs.applies.outputs.python-of }}"
    )
    assert env["ORG_PROPERTY_SEED"] == (
        "${{ needs.python-properties-seed.outputs.seed }}"
    )
    outputs = decoded.as_object(jobs["applies"]["outputs"], "outputs")
    for name in ("python-shards", "python-of"):
        assert outputs[name] == f"${{{{ steps.shards.outputs.{name} }}}}"
