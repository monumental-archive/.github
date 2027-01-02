"""Each runner `measured` shards is handed its share in its own terms (#2160).

belt/shard_runner.py names the runner a command runs, or none, and
refuses a share of a command that runs none (#3094). It lists each
runner's population, deals it by the times the default branch kept
(belt/shard.py, #2664), and hands the runner this shard's share: vitest
through the repository's own sequencer, which the adapter holds to the
share it dealt, nextest a profile that selects its tests, pytest its own
command with every other shard's test files deselected (#2177, #3066)
and `go test` a share of its packages. Where the row records, each is
asked for its own report of each unit's time.

nextest's rows run the belt's pinned nextest (#2666) on a planted
two-crate workspace, whose tests record themselves as they run. The
other rows call the adapter in process against stand-ins on PATH that
keep each runner's measured contract (the owner's ruling on #2160, the
measurements recorded there):

    vitest   k from 1; without a sequencer that reads the share, files
             sorted by sha1 of "/<root-relative path>", cut in
             contiguous slices, the first N mod n one longer; k < 1,
             k > n and n above the file count exit 1. With
             ORG_SHARD_SHARE set, the repository's sequencer keeps the
             files it names, one to a line (belt/shard_runner.py's
             protocol); STUB_NO_SEQUENCER stands in for a config that
             names none. `list --filesOnly` prints as vitest 5.1.2
             does: with `--json`, an array of objects whose `file` is
             absolute; without, one line a file, each led by
             `[<project>] ` where STUB_PROJECTS names projects, a file
             listed once per project.
    pytest   no shard of its own; `--collect-only --verbosity=-1
             -o verbosity_test_cases=-1` prints one `file::test` line
             per test, and a run runs the files its paths name, all of
             them where it names none, less each `--deselect=<file>::`.
    go       no shard of its own; `go list` prints import paths sorted,
             and `go test` runs the packages it is given.

Each stand-in's `run` runs its own share by that contract and records
it, so a row holds the adapter's report to what the runner ran, and the
shards' union to the whole suite with nothing twice; each records the
listings it was asked for, so a row holds the adapter's argv too. The
real vitest is proven in its repository's own gate
(monumental-archive#706): the belt pins neither node nor vitest.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import (
    cargo_workspace,
    decoded,
    findings,
    pytest_env,
    pytest_run,
    shard,
    shard_runner,
    shard_times,
)
from belt.tree import MISE
from tests.support import shared as support
from tests.support.answering import Answer, Call, answering

if TYPE_CHECKING:
    from collections.abc import Mapping

    from tests.support import standins

# The stand-ins, one Python script per runner. Each reads its fixture
# from the environment and writes what its `run` ran to STUB_RAN.
# Every stand-in but pytest's appends each listing's argv to STUB_LISTED,
# one listing a line, its words NUL-separated.
VITEST = r"""
import hashlib, json, os, sys
files = os.environ["STUB_FILES"].split()
args = sys.argv[1:]
if os.environ.get("STUB_FAIL"):
    sys.stdout.buffer.write(b"\xff listed\n")
    sys.exit("vitest broke")
def listed():
    if "STUB_LISTED" in os.environ:
        with open(os.environ["STUB_LISTED"], "a") as out:
            out.write("\0".join(args) + "\n")
spec = next((a.split("=", 1)[1] for a in args if a.startswith("--shard=")), None)
def share():
    if spec is None:
        return files
    k, n = (int(x) for x in spec.split("/"))
    if k < 1 or k > n:
        sys.exit("Error: --shard <index> must be a positive number less then <count>")
    if n > len(files):
        sys.exit("Error: --shard <count> must be a smaller than count of test files.")
    if os.environ.get("ORG_SHARD_SHARE") and not os.environ.get("STUB_NO_SEQUENCER"):
        with open(os.environ["ORG_SHARD_SHARE"]) as named:
            return named.read().splitlines()
    order = sorted(files, key=lambda f: hashlib.sha1(("/" + f).encode()).hexdigest())
    base, extra = divmod(len(order), n)
    if extra >= k:
        start, end = (base + 1) * (k - 1), (base + 1) * k
    else:
        start = extra * (base + 1) + (k - extra - 1) * base
        end = start + base
    return order[start:end]
projects = os.environ.get("STUB_PROJECTS", "").split() or [""]
if args[0] == "list" and "--json" in args:
    listed()
    print(json.dumps([
        {"file": os.path.join(os.getcwd(), f), "projectName": p}
        for f in sorted(share())
        for p in projects
    ]))
elif args[0] == "list":
    listed()
    print("\n".join(
        f"[{p}] {f}" if p else f for f in sorted(share()) for p in projects
    ))
elif args[0] == "run":
    with open(os.environ["STUB_RAN"], "a") as out:
        out.write("".join(f"{f}\n" for f in share()))
"""

PYTEST = r"""
import os, sys
files = os.environ["STUB_FILES"].split()
args = sys.argv[1:]
given = [a for a in args if a in files or a == "tests"]
chosen = [
    f
    for f in files
    if not given or any(f == g or f.startswith(g + "/") for g in given)
]
if "--collect-only" in args:
    if "STUB_LISTED" in os.environ:
        with open(os.environ["STUB_LISTED"], "w") as listed:
            listed.write("\0".join(args))
    print("".join(f"{f}::test_one\n{f}::test_two\n" for f in chosen), end="")
    print(f"\n{2 * len(chosen)} tests collected in 0.01s")
else:
    with open(os.environ["STUB_RAN"], "a") as out:
        out.write(
            "".join(f"{f}\n" for f in chosen if f"--deselect={f}::" not in args)
        )
        out.write("argv " + " ".join(args) + "\n")
"""

# The pytest environment's interpreter: `-m pytest`, handed to the pytest
# stand-in beside it.
PYTHON3 = r"""
import os, sys
assert sys.argv[1:3] == ["-m", "pytest"], sys.argv
here = os.path.dirname(os.path.abspath(__file__))
os.execv(os.path.join(here, "pytest"), ["pytest", *sys.argv[3:]])
"""

GO = r"""
import os, sys
packages = os.environ["STUB_PACKAGES"].split()
args = sys.argv[1:]
def listed():
    if "STUB_LISTED" in os.environ:
        with open(os.environ["STUB_LISTED"], "a") as out:
            out.write("\0".join(args) + "\n")
if args[0] == "list":
    listed()
    print("\n".join(sorted(packages)))
elif args[0] == "test":
    ran = [a for a in args[1:] if a in packages]
    with open(os.environ["STUB_RAN"], "a") as out:
        out.write("".join(f"{p}\n" for p in ran))
        out.write("argv " + " ".join(args) + "\n")
"""


TRUE: list[str] = ["true"]


def vitest_key(path: str) -> str:
    """Sort a file as vitest's sequencer does: sha1 of its root-relative path.

    Returns:
        The hex digest.

    """
    return hashlib.sha1(f"/{path}".encode(), usedforsecurity=False).hexdigest()


class Runner:
    """A stand-in on PATH, the adapter run against it shard by shard."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, store: standins.Store
    ) -> None:
        """Plant the stand-ins, and name the reports directory."""
        self.make_env = env
        self.base = tmp_path
        self.bin = self.base / "bin"
        self.reports = self.base / "reports"
        self.ran = self.base / "ran"
        stubs = (
            ("vitest", VITEST),
            ("pytest", PYTEST),
            ("python3", PYTHON3),
            ("go", GO),
        )
        for name, body in stubs:
            store.toolchain(self.bin / name, f"#!{sys.executable}\n{body}")

    def enter(
        self, monkeypatch: pytest.MonkeyPatch, spec: str, fixture: dict[str, str]
    ) -> None:
        """Stand in the tree as shard `spec` of `test:suite`, the stubs answering."""
        env = self.make_env(
            PATH=f"{self.bin}:/usr/bin:/bin",
            ORG_SHARD=spec,
            ORG_SHARD_TASK="test:suite",
            ORG_SHARD_REPORTS=str(self.reports),
            STUB_RAN=str(self.ran),
            **fixture,
        )
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(pytest_env, "python", lambda: str(self.bin / "python3"))
        monkeypatch.chdir(self.base)

    def share(
        self,
        argv: list[str],
        fixture: dict[str, str],
        gained: dict[str, str] | None = None,
    ) -> list[str]:
        """Run what the adapter handed one shard, as the gate's rows do.

        `gained` is what the adapter added to the run's environment.

        Returns:
            What the runner ran on that shard.

        """
        self.ran.write_text("")
        if argv != ["true"]:
            ran = subprocess.run(
                argv,
                cwd=self.base,
                env=self.make_env(
                    PATH=f"{self.bin}:/usr/bin:/bin",
                    STUB_RAN=str(self.ran),
                    **fixture,
                    **(gained or {}),
                ),
                capture_output=True,
                text=True,
            )
            assert ran.returncode == 0, ran.stderr
        lines = self.ran.read_text().splitlines()
        return [line for line in lines if not line.startswith("argv ")]

    def whole(self, n: int, shares: list[list[str]], population: list[str]) -> None:
        """Hold the shards to the population and the reports to the shares."""
        ran = sorted(item for share in shares for item in share)
        assert sorted(population) == ran
        assert shard.union(shard.load(self.reports), {"test:suite": n}) == []
        reported: dict[int, list[str]] = {}
        for doc in shard.load(self.reports):
            k = decoded.as_int(doc.get("shard"), "shard")
            items = decoded.as_array(doc.get("ran"), "ran")
            reported[k] = sorted(decoded.as_str(i, "ran") for i in items)
        mine = {k: sorted(share) for k, share in enumerate(shares, 1) if share}
        assert mine == {k: v for k, v in reported.items() if v}


@pytest.fixture
def runner(tmp_path: Path, env: support.Env, store: standins.Store) -> Runner:
    """Give each row its own Runner.

    Returns:
        The row's Runner.

    """
    return Runner(tmp_path, env=env, store=store)


@pytest.fixture
def _own_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run pytest for real, on the environment this suite runs in."""
    monkeypatch.setattr(pytest_env, "python", lambda: sys.executable)


@pytest.mark.parametrize(
    ("line", "run"),
    [
        ("pytest", ("pytest", "pytest", "")),
        ("pytest -q tests", ("pytest", "pytest", "-q tests")),
        ("vitest", ("vitest", "vitest", "")),
        ("vitest run --project unit", ("vitest", "vitest", "--project unit")),
        ("vitest src list", ("vitest", "vitest", "src list")),
        ("pnpm vitest run src", ("vitest", "pnpm vitest", "src")),
        ("pnpm exec vitest src", ("vitest", "pnpm exec vitest", "src")),
        ("bin/vitest run", ("vitest", "bin/vitest", "")),
        ("cargo nextest run", ("nextest", "cargo nextest", "")),
        (
            "nice -n 5 /bin/cargo nextest run --workspace",
            ("nextest", "nice -n 5 /bin/cargo nextest", "--workspace"),
        ),
        ("go test", ("go test", "go", "")),
        ("time /bin/go test -v ./a", ("go test", "time /bin/go", "-v ./a")),
    ],
)
def test_the_runner_of_a_command(line: str, run: tuple[str, str, str]) -> None:
    """Which runner, the words that start it, and the run's own arguments."""
    name, head, rest = run
    want = shard_runner.Run(name, head.split(), rest.split())
    assert shard_runner.runner(line.split()) == want


# What runs none of the four, each near one that does.
NO_RUNNER = [
    pytest.param("python3 -m pytest tests", id="pytest-as-a-module"),
    pytest.param("/venv/bin/pytest tests", id="a-path-to-pytest"),
    pytest.param("time pytest tests", id="pytest-not-first"),
    pytest.param("echo vitest", id="vitest-not-launched"),
    pytest.param("vitest watch src", id="vitest-not-run"),
    pytest.param("vitest list", id="vitest-list"),
    pytest.param("npx vitest run", id="vitest-by-npx"),
    pytest.param("bunx vitest run", id="vitest-by-bunx"),
    pytest.param("cargo test --workspace", id="cargo-not-nextest"),
    pytest.param("cargo nextest archive", id="nextest-not-run"),
    pytest.param("go vet ./...", id="go-not-test"),
    pytest.param("make test", id="test-not-after-go"),
    pytest.param("python3 setup.py", id="no-runner-named"),
]


@pytest.mark.parametrize("line", [*NO_RUNNER, pytest.param("", id="no-word")])
def test_a_command_that_runs_none(line: str) -> None:
    """No runner: a pytest run's one spelling is `pytest …` (#3094)."""
    assert shard_runner.runner(line.split()) is None


@pytest.mark.parametrize("line", NO_RUNNER)
def test_a_share_of_no_runner_is_refused(
    line: str, runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command never goes on whole, and nothing is reported."""
    runner.enter(monkeypatch, "1/2", {})
    with pytest.raises(findings.RefusedError) as refused:
        shard_runner.share(line.split(), 1, 2)
    assert str(refused.value).startswith(f"shard 1/2: `{line}` runs no runner ")
    assert not runner.reports.exists()


def test_a_doctest_run_is_refused_in_these_words() -> None:
    """Cargo's own test run takes no share: the shard, the command, why."""
    with pytest.raises(findings.RefusedError) as refused:
        shard_runner.share(["cargo", "test", "--doc"], 1, 2)
    assert str(refused.value) == (
        "shard 1/2: `cargo test --doc` runs no runner the belt can take a share"
        " of (pytest, vitest, nextest or go test), so every shard would run all"
        " of it"
    )


FILES = [
    "src/a.test.ts",
    "src/b.test.ts",
    "src/c.test.ts",
    "lib/d.test.ts",
    "e.test.ts",
]


@pytest.mark.parametrize("n", [2, 3])
def test_two_and_three_shards_run_the_suite_once(
    runner: Runner, n: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """1/2 and 2/2, then 1/3 to 3/3: every file once, as reported.

    The run carries the share's file, which the repository's sequencer keeps.
    """
    fixture = {"STUB_FILES": " ".join(FILES)}
    shares: list[list[str]] = []
    for k in range(1, n + 1):
        runner.enter(monkeypatch, f"{k}/{n}", fixture)
        handed = shard_runner.share(["vitest", "run", "src"], k, n)
        shares.append(runner.share(handed.command, fixture, handed.env))
    runner.whole(n, shares, FILES)


def test_the_contract_the_stand_in_keeps(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the share: the first N mod n slices one longer, sha1 order."""
    order = sorted(FILES, key=vitest_key)
    shares: list[list[str]] = []
    for k in (1, 2):
        runner.enter(monkeypatch, f"{k}/2", {"STUB_FILES": " ".join(FILES)})
        handed = shard_runner.share(["vitest", "run"], k, 2)
        shares.append(runner.share(handed.command, {"STUB_FILES": " ".join(FILES)}))
    assert [sorted(order[:3]), sorted(order[3:])] == [sorted(s) for s in shares]


def test_the_command_gains_the_flag(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`run` and the repository's own arguments kept, `--shard` appended."""
    runner.enter(monkeypatch, "2/2", {"STUB_FILES": " ".join(FILES)})
    handed = shard_runner.share(["vitest", "--project", "unit"], 2, 2)
    assert handed.command == ["vitest", "run", "--project", "unit", "--shard=2/2"]


def test_a_vitest_with_projects_is_handed_root_relative_paths(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two projects list each file: the share holds bare root-relative paths.

    vitest's text listing leads each file with `[<project>] `, a name
    the repository's sequencer never matches (#2739); the share comes
    from the JSON listing, each file once, and vitest keeps it.
    """
    fixture = {"STUB_FILES": " ".join(FILES), "STUB_PROJECTS": "unit stack"}
    runner.enter(monkeypatch, "1/2", fixture)
    handed = shard_runner.share(["vitest", "run"], 1, 2)
    dealt = shard.deal(sorted(FILES), 2, {})[0]
    share = Path(handed.env["ORG_SHARD_SHARE"])
    assert share.read_text() == "\n".join(dealt)
    assert runner.share(handed.command, fixture, handed.env) == dealt


def test_more_shards_than_files_is_red(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """More shards than files: vitest refuses, so the adapter is red, by name."""
    runner.enter(monkeypatch, "1/9", {"STUB_FILES": " ".join(FILES)})
    with pytest.raises(findings.RefusedError, match="so the share cannot be listed"):
        shard_runner.share(["vitest", "run"], 1, 9)
    err = capfd.readouterr().err
    assert "--shard <count> must be a smaller than count of test files" in err


# A two-crate workspace for the real nextest (#2666): a library test
# binary each, and an integration test binary, every test appending its
# unit, `<binary-id> <test>`, to the file RAN names as it runs.
RECORD = """
fn ran(unit: &str) {
    use std::io::Write;
    let path = std::env::var("RAN").expect("RAN names the record");
    let mut out = std::fs::OpenOptions::new()
        .append(true)
        .create(true)
        .open(path)
        .unwrap();
    // One write per line: tests run side by side, each its own process.
    out.write_all(format!("{unit}\n").as_bytes()).unwrap();
}
"""
WORKSPACE = {
    "Cargo.toml": '[workspace]\nmembers = ["alpha", "beta"]\nresolver = "3"\n',
    "alpha/Cargo.toml": (
        '[package]\nname = "alpha"\nversion = "0.1.0"\nedition = "2024"\n'
        "publish = false\n"
    ),
    "beta/Cargo.toml": (
        '[package]\nname = "beta"\nversion = "0.1.0"\nedition = "2024"\n'
        "publish = false\n"
        '[[test]]\nname = "named"\nharness = false\n'
    ),
    "alpha/src/lib.rs": (
        "#[cfg(test)]\nmod tests {\n"
        + RECORD
        + '#[test]\nfn t_one() { ran("alpha tests::t_one") }\n'
        + '#[test]\nfn t_two() { ran("alpha tests::t_two") }\n}\n'
    ),
    "beta/src/lib.rs": (
        "#[cfg(test)]\nmod tests {\n"
        + RECORD
        + '#[test]\nfn t_one() { ran("beta tests::t_one") }\n}\n'
    ),
    "beta/tests/it.rs": (
        RECORD
        + '#[test]\nfn t_three() { ran("beta::it t_three") }\n'
        + '#[test]\nfn t_four() { ran("beta::it t_four") }\n'
    ),
    # A harness of its own may name a test in words, as nextest allows, and
    # in what ends a name in a filterset.
    "beta/tests/named.rs": (
        RECORD
        + """
fn main() {
    let given = |flag: &str| std::env::args().any(|word| word == flag);
    if !given("--list") {
        ran("beta::named a) name, in words");
    } else if !given("--ignored") {
        println!("a) name, in words: test");
    }
}
"""
    ),
}
TESTS = [
    "alpha tests::t_one",
    "alpha tests::t_two",
    "beta tests::t_one",
    "beta::it t_four",
    "beta::it t_three",
    "beta::named a) name, in words",
]


class Workspace(NamedTuple):
    """The planted workspace, built once, and where cargo builds it."""

    root: Path
    target: Path


@pytest.fixture(scope="module")
def workspace(tmp_path_factory: pytest.TempPathFactory, env: support.Env) -> Workspace:
    """Plant the workspace and build its tests once, with the pinned nextest.

    Returns:
        The workspace.

    """
    root = tmp_path_factory.mktemp("workspace")
    for name, text in WORKSPACE.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    target = root / "target"
    nextest = support.tool("cargo-nextest")
    built = subprocess.run(
        [nextest, "nextest", "list", "--workspace"],
        cwd=root,
        env=env(CARGO_TARGET_DIR=str(target)),
        capture_output=True,
        text=True,
    )
    assert built.returncode == 0, built.stderr
    return Workspace(root, target)


class Nextest:
    """The real nextest over the planted workspace, shard by shard."""

    def __init__(self, tmp_path: Path, workspace: Workspace, env: support.Env) -> None:
        """Hold the row's reports directory and the record its tests write."""
        self.workspace = workspace
        self.make_env = env
        self.reports = tmp_path / "reports"
        self.ran = tmp_path / "ran"

    def env(self, **extra: str) -> dict[str, str]:
        """Build the environment a row's cargo runs under.

        Returns:
            The suite's environment, the workspace's target, the record.

        """
        return self.make_env(
            CARGO_TARGET_DIR=str(self.workspace.target), RAN=str(self.ran), **extra
        )

    def enter(self, monkeypatch: pytest.MonkeyPatch, spec: str) -> None:
        """Stand in the workspace as shard `spec` of `test:suite`, recording."""
        values = self.env(
            ORG_SHARD=spec,
            ORG_SHARD_TASK="test:suite",
            ORG_SHARD_REPORTS=str(self.reports),
        )
        for name, value in values.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.workspace.root)

    def share(self, argv: list[str]) -> list[str]:
        """Run what the adapter handed one shard, as the gate's rows do.

        Returns:
            The tests that ran on that shard, as each recorded itself.

        """
        self.ran.write_text("")
        if argv != TRUE:
            done = subprocess.run(
                argv,
                cwd=self.workspace.root,
                env=self.env(),
                capture_output=True,
                text=True,
            )
            assert done.returncode == 0, done.stderr
        return sorted(self.ran.read_text().splitlines())


@pytest.fixture
def nextest(tmp_path: Path, workspace: Workspace, env: support.Env) -> Nextest:
    """Give each row its own reports over the one built workspace.

    Returns:
        The row's Nextest.

    """
    return Nextest(tmp_path, workspace, env)


@pytest.mark.usefixtures("machine_pins")
@pytest.mark.parametrize("n", [2, 3])
def test_nextest_two_and_three_shards_run_the_suite_once(
    nextest: Nextest,
    n: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every test on exactly one shard; the population is nextest's list."""
    shares: list[list[str]] = []
    for k in range(1, n + 1):
        nextest.enter(monkeypatch, f"{k}/{n}")
        command = ["cargo", "nextest", "run", "--workspace", "--all-features"]
        shares.append(nextest.share(shard_runner.share(command, k, n).command))
    ran = sorted(test for share in shares for test in share)
    assert ran == TESTS
    reports = shard.load(nextest.reports)
    assert shard.union(reports, {"test:suite": n}) == []
    for doc in reports:
        assert (doc["runner"], doc["scope"]) == (
            "nextest",
            "--workspace --all-features",
        )
        assert doc["population"] == TESTS
        assert doc["ran"] == shares[decoded.as_int(doc["shard"], "shard") - 1]


def handed_config(command: list[str]) -> dict[str, object]:
    """Read the belt's profile in the tool config a command names.

    Returns:
        The profile's table.

    """
    named = command[command.index("--tool-config-file") + 1]
    doc = decoded.toml_file(Path(named.removeprefix("org:")))
    profiles = decoded.as_object(doc["profile"], "profile")
    return decoded.as_object(profiles["org"], "profile.org")


@pytest.mark.usefixtures("machine_pins")
def test_a_shards_tests_are_the_profiles_default_filter(
    nextest: Nextest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Its share by stored time, in the config, and no `-E` on the command line.

    `beta::it t_four` took most of the time: alone on shard 1.
    """
    times = tmp_path / "shard-times.json"
    stored: dict[str, dict[str, float]] = {
        "test:suite": dict.fromkeys(TESTS, 0.1) | {"beta::it t_four": 9.0}
    }
    times.write_text(json.dumps(stored))
    nextest.enter(monkeypatch, "2/2")
    monkeypatch.setenv(shard.TIMES, str(times))
    handed = shard_runner.share(["cargo", "nextest", "run", "--workspace"], 2, 2)
    config = shard.recording("nextest", ".nextest.toml")
    assert handed.command == [
        *("cargo", "nextest", "run", "--workspace"),
        *("--tool-config-file", f"org:{config}", "--profile", "org"),
    ]
    report = shard.recording("nextest", ".nextest.xml")
    assert handed_config(handed.command) == {
        "default-filter": (
            "(((binary_id(=alpha) & test(=tests::t_one))"
            " | (binary_id(=alpha) & test(=tests::t_two)))"
            " | ((binary_id(=beta) & test(=tests::t_one))"
            " | ((binary_id(=beta::it) & test(=t_three))"
            " | (binary_id(=beta::named) & test(=a\\u{29}\\u{20}name\\u{2c}\\u{20}in"
            "\\u{20}words)))))"
        ),
        "junit": {"path": str(report)},
    }
    assert nextest.share(handed.command) == [u for u in TESTS if u != "beta::it t_four"]


@pytest.mark.usefixtures("machine_pins")
def test_a_command_with_its_own_filter_runs_the_shards_share_of_it(
    nextest: Nextest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each shard its own tests of the `-E`, and never the whole of it (#3303)."""
    asked = ["cargo", "nextest", "run", "--workspace", "-E", "package(beta)"]
    shares: list[list[str]] = []
    for k in (1, 2):
        nextest.enter(monkeypatch, f"{k}/2")
        shares.append(nextest.share(shard_runner.share(asked, k, 2).command))
    beta = [unit for unit in TESTS if unit.startswith("beta")]
    assert shares == shard.deal(beta, 2, {})


@pytest.mark.usefixtures("machine_pins")
def test_a_command_with_ignore_default_filter_is_refused_by_name(
    nextest: Nextest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The share is that filter: every shard would run the whole suite (#3303)."""
    nextest.enter(monkeypatch, "1/2")
    asked = ["cargo", "nextest", "run", "--ignore-default-filter", "--workspace"]
    with pytest.raises(findings.RefusedError, match=r".") as refused:
        shard_runner.share(asked, 1, 2)
    assert str(refused.value) == (
        "shard 1/2: `cargo nextest run --ignore-default-filter --workspace` passes"
        " --ignore-default-filter, and a shard's tests are that filter, so every"
        " shard would run all of them"
    )
    assert shard.load(nextest.reports) == []


@pytest.mark.usefixtures("machine_pins")
def test_a_whole_task_may_ignore_the_default_filter(
    nextest: Nextest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One shard of one is every test, whatever selects them (#4014)."""
    nextest.enter(monkeypatch, "1/1")
    asked = ["cargo", "nextest", "run", "--ignore-default-filter", "--workspace"]
    assert nextest.share(shard_runner.share(asked, 1, 1).command) == TESTS


@pytest.mark.usefixtures("machine_pins")
def test_a_default_profile_of_the_repository_still_holds(
    nextest: Nextest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The belt's profile inherits it: here, that no test's line is printed."""
    config = tmp_path / "nextest.toml"
    said: list[bool] = []
    for level in ("pass", "none"):
        config.write_text(f'[profile.default]\nstatus-level = "{level}"\n')
        nextest.enter(monkeypatch, "1/2")
        asked = ["cargo", "nextest", "run", "--workspace", "--config-file", str(config)]
        handed = shard_runner.share(asked, 1, 2)
        done = subprocess.run(
            handed.command, env=nextest.env(), capture_output=True, text=True
        )
        assert done.returncode == 0, done.stderr
        said.append("PASS" in done.stderr)
    assert said == [True, False]


@pytest.mark.parametrize(
    ("names", "tree"),
    [
        ("a", "a"),
        ("ab", "(a | b)"),
        ("abc", "(a | (b | c))"),
        ("abcdefgh", "(((a | b) | (c | d)) | ((e | f) | (g | h)))"),
    ],
)
def test_a_shares_filter_is_a_tree_of_halves(names: str, tree: str) -> None:
    """Each letter of the tree is that test's term (#4040)."""
    terms = {ord(name): f"(binary_id(=nx) & test(={name}))" for name in names}
    share = [f"nx {name}" for name in names]
    assert shard_runner.filterset(share) == tree.translate(terms)


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="Windows has no limit to set: its own stack is the megabyte",
)
@pytest.mark.usefixtures("machine_pins")
def test_a_share_of_thousands_is_read_on_a_one_megabyte_stack(
    nextest: Nextest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """8,000 names, the first and the last of them tests there are (#4040)."""
    nextest.enter(monkeypatch, "1/1")
    others = [f"alpha tests::gone_{i}" for i in range(7998)]
    listing = [
        *("cargo", "nextest", "list", "--workspace", "--message-format", "json"),
        *shard_runner.profile([TESTS[0], *others, TESTS[-1]]),
    ]
    done = subprocess.run(
        ["/bin/sh", "-c", 'ulimit -s 1024 && exec "$@"', "sh", *listing],
        env=nextest.env(),
        capture_output=True,
    )
    assert done.returncode == 0, done.stderr
    assert shard_runner.matching(done.stdout) == [TESTS[0], TESTS[-1]]


@pytest.mark.parametrize(
    ("name", "spelt"),
    [
        ("tests::a_b-c", "tests::a_b-c"),
        ("é", "é"),
        ("\U0001d41a", "\U0001d41a"),
        ("a\\b", "a\\u{5c}b"),
        ('q"q', "q\\u{22}q"),
        ("x) | all(", "x\\u{29}\\u{20}\\u{7c}\\u{20}all\\u{28}"),
        (" ends ", "\\u{20}ends\\u{20}"),
        ("t\ta\x7f", "t\\u{9}a\\u{7f}"),
    ],
)
def test_a_name_is_escaped_for_the_filterset_and_for_toml(
    name: str, spelt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What TOML gives back is the filterset that names the one test."""
    monkeypatch.delenv(shard.REPORTS, raising=False)
    command = shard_runner.profile([f"nx::odd {name}"])
    assert handed_config(command) == {
        "default-filter": f"(binary_id(=nx::odd) & test(={spelt}))"
    }


@pytest.mark.usefixtures("machine_pins")
def test_a_bare_nextest_run_is_handed_its_share(
    nextest: Nextest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`cargo nextest run` and no word after it is a nextest run too."""
    nextest.enter(monkeypatch, "1/2")
    handed = shard_runner.share(["cargo", "nextest", "run"], 1, 2)
    assert nextest.share(handed.command) == shard.deal(TESTS, 2, {})[0]


@pytest.mark.usefixtures("machine_pins")
def test_nextests_junit_report_times_each_test_it_ran(
    nextest: Nextest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The profile's report, beside the shard's, names its share's tests."""
    nextest.enter(monkeypatch, "1/2")
    handed = shard_runner.share(["cargo", "nextest", "run", "--workspace"], 1, 2)
    ran = nextest.share(handed.command)
    report = shard.recording("nextest", ".nextest.xml")
    assert report is not None
    assert sorted(shard_times.nextest_report(report)) == ran


@pytest.mark.usefixtures("machine_pins")
def test_the_config_is_written_for_a_shard_that_records_nothing(
    nextest: Nextest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No reports directory: the share alone, no JUnit report, and it runs."""
    nextest.enter(monkeypatch, "1/5")
    monkeypatch.delenv(shard.REPORTS)
    handed = shard_runner.share(["cargo", "nextest", "run", "-p", "alpha"], 1, 5)
    assert handed.command[:5] == ["cargo", "nextest", "run", "-p", "alpha"]
    assert handed.command[7:] == ["--profile", "org"]
    assert handed_config(handed.command) == {
        "default-filter": "(binary_id(=alpha) & test(=tests::t_one))"
    }
    assert nextest.share(handed.command) == ["alpha tests::t_one"]


@pytest.mark.usefixtures("machine_pins")
def test_a_shard_dealt_nothing_runs_true(
    nextest: Nextest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two tests on three shards: the third runs `true`, never exit 4."""
    nextest.enter(monkeypatch, "3/3")
    handed = shard_runner.share(["cargo", "nextest", "run", "-p", "alpha"], 3, 3)
    assert handed.command == TRUE


@pytest.mark.parametrize(
    ("line", "build", "tests", "run"),
    [
        ("", "", "", ""),
        ("--workspace -E all()", "--workspace", "-E all()", ""),
        ("--no-fail-fast -p a --locked", "-p a --locked", "", "--no-fail-fast"),
        ("--features=x y", "--features=x", "y", ""),
        ("--timings=html y", "--timings=html", "y", ""),
        ("--release y -p", "--release -p", "y", ""),
        ("--exclude a -- --release -p b", "--exclude a", "-- --release -p b", ""),
        ("--no-fail-fast -- --release", "", "-- --release", "--no-fail-fast"),
        ("--retries 2 y", "", "y", "--retries 2"),
        ("--retries=2 y", "", "y", "--retries=2"),
        ("y --retries", "", "y", "--retries"),
        ("-j 2 y", "", "y", "-j 2"),
        ("-j=2 y", "", "y", "-j=2"),
        ("-j2 y", "", "y", "-j2"),
        ("--jobs 2 y", "", "y", "--jobs 2"),
        ("--ff y", "", "y", "--ff"),
        ("--nff y", "", "y", "--nff"),
        ("--nocapture y", "", "y", "--nocapture"),
        ("--message-format human y", "", "y", "--message-format human"),
        ("-R latest y", "", "-R latest y", ""),
        ("-pname y", "-pname", "y", ""),
        ("-p name y", "-p name", "y", ""),
        ("-p=name y", "-p=name", "y", ""),
        ("-Fx y", "-Fx", "y", ""),
        ("-Eall() y", "", "-Eall() y", ""),
        ("-", "", "-", ""),
        ("-r y", "-r", "y", ""),
        ("-v y", "", "-v y", ""),
        ("-r-release", "-r-release", "", ""),
        ("-- -pname -rj2", "", "-- -pname -rj2", ""),
        (
            "--no-capture -- --no-capture -j 2",
            "",
            "-- --no-capture -j 2",
            "--no-capture",
        ),
    ],
)
def test_a_nextest_commands_words_are_told_apart(
    line: str, build: str, tests: str, run: str
) -> None:
    """What is built, which tests there are, how they are run (#3384, #4033)."""
    parted = shard_runner.nextest_parted(line.split())
    assert [word for _, word in parted] == line.split()
    part = shard_runner.Part
    for which, want in ((part.BUILD, build), (part.TESTS, tests), (part.RUN, run)):
        assert [word for whose, word in parted if whose is which] == want.split()


@pytest.mark.parametrize(
    ("line", "parted"),
    [
        ("-rpname y", [("BUILD", "-r"), ("BUILD", "-pname"), ("TESTS", "y")]),
        (
            "-rp name y",
            [("BUILD", "-r"), ("BUILD", "-p"), ("BUILD", "name"), ("TESTS", "y")],
        ),
        ("-rj2 y", [("BUILD", "-r"), ("RUN", "-j2"), ("TESTS", "y")]),
        ("-vpname y", [("TESTS", "-v"), ("BUILD", "-pname"), ("TESTS", "y")]),
        ("-vrpname", [("TESTS", "-v"), ("BUILD", "-r"), ("BUILD", "-pname")]),
        ("-rrj2", [("BUILD", "-r"), ("BUILD", "-r"), ("RUN", "-j2")]),
        ("-rEall()", [("BUILD", "-r"), ("TESTS", "-Eall()")]),
    ],
)
def test_short_options_in_one_word_are_a_word_each(
    line: str, parted: list[tuple[str, str]]
) -> None:
    """Letter by letter, as nextest reads them, each with its own part (#4038)."""
    assert shard_runner.nextest_parted(line.split()) == [
        (shard_runner.Part[part], word) for part, word in parted
    ]


@pytest.mark.parametrize("line", ["cargo test --workspace", "pytest tests"])
def test_a_build_of_no_nextest_run_is_refused(line: str) -> None:
    """No runner, and another one: only nextest packs a build (#3384)."""
    with pytest.raises(findings.RefusedError, match=r".") as refused:
        shard_runner.pack(line.split(), {}, "/kept/build.tar.zst")
    assert str(refused.value) == (
        f"`{line}` is no `cargo nextest run`, whose build is the only one the belt"
        " can pack, for a test task whose file says `# gate: platform-build` or that"
        " has several shards"
    )


@pytest.mark.parametrize("line", ["cargo test --doc", "pytest tests"])
def test_a_task_handed_a_build_it_cannot_run_is_refused(line: str) -> None:
    """A packed task that is not the one that built: in the same words (#4014)."""
    with pytest.raises(findings.RefusedError, match=r".") as built:
        shard_runner.pack(line.split(), {}, "/kept/build.tar.zst")
    with pytest.raises(findings.RefusedError, match=r".") as handed:
        shard_runner.hold_build(line.split(), {}, "/kept/build.tar.zst")
    assert str(handed.value) == str(built.value)


RUN = ["cargo", "nextest", "run"]


@pytest.mark.parametrize(
    ("asked", "values", "said"),
    [
        ("--workspace --test it", {"A": "1"}, "A=1 --workspace --test it"),
        ("-E all()", {"A": "1"}, "A=1"),
        ("--locked --workspace", {"A": "1"}, "A=1 --locked --workspace"),
        (
            "--workspace --locked",
            {"A": "1", "RUSTFLAGS": "-Cx"},
            "A=1 RUSTFLAGS=-Cx --workspace --locked",
        ),
        ("--workspace --locked", {"A": "2"}, "A=2 --workspace --locked"),
        ("--workspace --locked", {}, "--workspace --locked"),
    ],
    ids=[
        "one option more",
        "no option",
        "another order",
        "one value more",
        "another value",
        "no value",
    ],
)
def test_a_command_of_another_build_is_refused_by_what_both_ask(
    asked: str, values: dict[str, str], said: str, tmp_path: Path
) -> None:
    """It would run a build it did not ask for: options and values, whole (#4014)."""
    archive = str(tmp_path / "build.tar.zst")
    own = [*RUN, "--workspace", "--locked", "--no-fail-fast"]
    shard_runner.pack(own, {"A": "1"}, archive)
    with pytest.raises(findings.RefusedError, match=r".") as refused:
        shard_runner.hold_build([*RUN, *asked.split()], values, archive)
    assert str(refused.value) == (
        f"the command asks for the build `{said}`, and the one it is handed was made"
        " with `A=1 --workspace --locked`"
    )
    [remedy] = refused.value.detail
    assert remedy == (
        "the test tasks that run from a platform's build set the same values on their"
        " commands and name the same cargo options, in the same order, and choose"
        " their tests by nextest's own -E; a task that needs another build drops"
        " `# gate: platform-build`"
    )


def test_a_short_option_with_its_value_on_names_another_build(tmp_path: Path) -> None:
    """`-pa` is no run of the build `-pb` made (#4038)."""
    archive = str(tmp_path / "build.tar.zst")
    shard_runner.pack([*RUN, "-pb"], {}, archive)
    with pytest.raises(findings.RefusedError, match=r".") as refused:
        shard_runner.hold_build([*RUN, "-pa"], {}, archive)
    assert str(refused.value) == (
        "the command asks for the build `-pa`, and the one it is handed was made with"
        " `-pb`"
    )


@pytest.mark.parametrize("line", ["", "--success-output final -j2 --no-fail-fast"])
def test_a_command_of_the_same_build_is_held_and_let_go(
    line: str, tmp_path: Path
) -> None:
    """Its own tests, its values in another order and how it runs ask for no other."""
    archive = str(tmp_path / "build.tar.zst")
    shard_runner.pack([*RUN, "--locked"], {"A": "1", "B": ""}, archive)
    asked = [*RUN, "-E", "all()", "--locked", *line.split()]
    shard_runner.hold_build(asked, {"B": "", "A": "1"}, archive)


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("[]", " is not an object"),
        ('{"values": {}}', ": cargo is not a list"),
        ('{"cargo": [1], "values": {}}', ": cargo is not a string"),
        ('{"cargo": []}', ": values is not an object"),
        ('{"cargo": [], "values": {"A": 1}}', ": A is not a string"),
    ],
)
def test_a_builds_file_off_its_shape_is_refused_by_its_name(
    text: str, why: str, tmp_path: Path
) -> None:
    """No build is taken for the one a command names on a file nobody can read."""
    archive = str(tmp_path / "build.tar.zst")
    path = shard_runner.build_file(archive)
    path.write_text(text)
    with pytest.raises(decoded.UndecodableError, match=r".") as refused:
        shard_runner.hold_build(RUN, {}, archive)
    assert str(refused.value) == f"{path}{why}"


@pytest.mark.parametrize(
    ("cargo", "dealt", "packed"),
    [
        pytest.param(
            "--workspace", (1, 1), True, id="a whole task, from its platform's build"
        ),
        pytest.param("-pname", (1, 1), True, id="a package written on to its letter"),
        pytest.param("--workspace", (2, 3), False, id="a shard that builds"),
    ],
)
@pytest.mark.parametrize(
    "after",
    [
        pytest.param([], id="no terminator"),
        pytest.param(["--", "--skip", "slow"], id="a terminator"),
    ],
)
def test_a_listing_and_a_run_are_each_handed_what_they_take(
    tmp_path: Path,
    cargo: str,
    dealt: tuple[int, int],
    after: list[str],
    *,
    packed: bool,
) -> None:
    """`list` refuses an option of the run's, which the run alone has (#4033).

    Beside a packed build both refuse cargo's, which the build alone has,
    however it is written (#4038). The belt's own words go before the
    command's `--`: what follows it is the test binary's (#4037).
    """
    choice = ["-E", "binary(=a)"]
    reporting = ["--success-output", "final", "-j", "2", "--no-fail-fast"]
    archive = str(tmp_path / "build.tar.zst")
    target = json.dumps({"target_directory": str(tmp_path / "target")})
    case = {"filter-match": {"status": "matches"}}
    suites = {"a": {"testcases": dict.fromkeys(["one", "three", "two"], case)}}

    def answer(call: Call) -> Answer:
        said = (
            target if "metadata" in call.argv else json.dumps({"rust-suites": suites})
        )
        return Answer(out=said.encode())

    k, n = dealt
    command = [*RUN, cargo, *choice, *reporting, *after]
    assert shard_runner.pack(command, {}, archive) == [
        *("cargo", "nextest", "archive", cargo, "--archive-file", archive)
    ]
    written = decoded.json_file(shard_runner.build_file(archive))
    assert written == {"cargo": [cargo], "values": {}}
    names = {
        shard.VARIABLE: f"{k}/{n}",
        shard.TASK: "test:suite",
        shard.REPORTS: str(tmp_path / "reports"),
    }
    with answering(answer, **names) as tools:
        handed = shard_runner.share(
            command,
            k,
            n,
            os.environ | ({shard.ARCHIVE: archive} if packed else {}),
        )
    build = (
        [
            *("--archive-file", archive),
            *("--extract-to", str(tmp_path), "--extract-overwrite"),
        ]
        if packed
        else [cargo]
    )
    assert tools.calls[-1].argv == [
        *("cargo", "nextest", "list", *build, *choice),
        *("--message-format", "json", *after),
    ]
    at = handed.command.index("--tool-config-file")
    assert handed.command[:at] == [*RUN, *build, *choice, *reporting]
    assert handed.command[at + 2 :] == ["--profile", shard_runner.PROFILE, *after]


@pytest.mark.parametrize(
    ("line", "want"),
    [
        ("", "+"),
        ("-p a -j 2 -- y", "-p a -j 2 + -- y"),
        ("--features -- y", "--features -- y +"),
        ("-j -- y -- z", "-j -- y + -- z"),
    ],
)
def test_the_belts_words_go_where_a_nextest_commands_options_end(
    line: str, want: str
) -> None:
    """Before the first `--` that is no value of cargo's or the run's (#4037)."""
    given = shard_runner.nextest_parted(line.split())
    assert shard_runner.nextest_with(given, ["+"]) == want.split()


@pytest.mark.usefixtures("machine_pins")
@pytest.mark.parametrize("n", [1, 3])
def test_a_shard_lists_and_runs_the_packed_build(
    nextest: Nextest, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, n: int
) -> None:
    """All from the archive, put back in the target directory the run names.

    That is the environment's the command will run in, which `measured`
    makes, and never this process's. nextest refuses cargo's own options
    beside the archive, so they go to the build alone, and the command's own
    filter stays (#3384), and so do the options `list` refuses (#4033). A
    task on one runner runs all of its tests so (#4014). What the command
    hands the test binary after `--` holds too: the test it skips is in no
    share and does not run (#4037).
    """
    archive = str(tmp_path / "build.tar.zst")
    asked = [*RUN, "--workspace", "-E", "package(beta)", "--success-output", "final"]
    asked += ["--", "--skip", "t_four"]
    packing = shard_runner.pack(asked, {}, archive)
    assert packing == [
        *("cargo", "nextest", "archive", "--workspace", "--archive-file", archive)
    ]
    done = subprocess.run(
        packing, cwd=nextest.workspace.root, env=nextest.env(), capture_output=True
    )
    assert done.returncode == 0, done.stderr
    there = tmp_path / "measured"
    there.mkdir()
    shares: list[list[str]] = []
    for k in range(1, n + 1):
        nextest.enter(monkeypatch, f"{k}/{n}")
        run_in = os.environ | {
            shard.ARCHIVE: archive,
            "CARGO_TARGET_DIR": str(there / "target"),
        }
        handed = shard_runner.share(asked, k, n, run_in).command
        assert handed[:9] == [
            *("cargo", "nextest", "run", "--archive-file", archive),
            *("--extract-to", str(there), "--extract-overwrite"),
            "-E",
        ]
        shares.append(nextest.share(handed))
    chosen = [u for u in TESTS if u.startswith("beta") and "t_four" not in u]
    assert shares == shard.deal(chosen, n, {})


def test_a_workspace_that_names_no_target_directory_is_said(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """There is nowhere to put the build back: what is missing, by name (#3384)."""

    def workspace(*, env: Mapping[str, str]) -> dict[str, object]:
        return dict.fromkeys(env, "a variable, and no target_directory")

    monkeypatch.setattr(cargo_workspace, "workspace", workspace)
    with pytest.raises(decoded.UndecodableError, match=r".") as refused:
        shard_runner.unpacked("/kept/build.tar.zst", {"A": "1"})
    assert str(refused.value) == "cargo metadata's target_directory is not a string"


PACKAGES = [
    "example.com/m/c",
    "example.com/m/a",
    "example.com/m/sub/d",
    "example.com/m/b",
]


TEST_FILES = [
    "tests/test_a.py",
    "tests/test_b.py",
    "tests/sub/test_c.py",
    "tests/test_d.py",
]


@pytest.mark.parametrize("n", [2, 3])
def test_the_share_is_this_shards_files_and_the_union_the_population(
    runner: Runner,
    n: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each shard runs its own files; together, every file once."""
    fixture = {"STUB_FILES": " ".join(TEST_FILES)}
    command = ["pytest", "-c", "mise/pytest.toml", "-n", "auto", "tests"]
    shares: list[list[str]] = []
    for k in range(1, n + 1):
        runner.enter(monkeypatch, f"{k}/{n}", fixture)
        handed = shard_runner.share(command, k, n)
        shares.append(runner.share(handed.command, fixture))
    runner.whole(n, shares, TEST_FILES)
    assert sorted(shares[0]) == sorted(TEST_FILES)[::n]


def test_the_command_stays_and_the_other_files_are_deselected(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command as given, then the report and the deselected files.

    `--stub-option` is no option pytest has: the adapter reads none, so
    the word after it stays its value, though it names a listed file.
    """
    runner.enter(monkeypatch, "1/2", {"STUB_FILES": " ".join(TEST_FILES)})
    command = ["pytest", "-c", "cfg.toml", "--durations=10"]
    command += ["tests", "--stub-option", "tests/test_a.py"]
    handed = shard_runner.share(command, 1, 2)
    report = shard.recording("pytest", ".pytest.xml")
    assert [
        *command,
        *("--junitxml", str(report), "-o", "junit_family=xunit1"),
        "--deselect=tests/test_a.py::",
        "--deselect=tests/test_d.py::",
    ] == handed.command


@pytest.mark.usefixtures("_own_environment")
def test_the_real_pytest_runs_each_file_on_one_shard(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The belt's pytest, a valued option before the paths, a test named.

    Each shard's own JUnit report names what it ran: the file the
    command names and the directory's are deselected alike. The command
    names one test of its file, so the file's other test, which fails,
    runs on no shard.
    """
    passing = "def test_one():\n    pass\n"
    (tmp_path / "suite").mkdir()
    for name in ("test_named.py", "suite/test_a.py", "suite/test_b.py"):
        (tmp_path / name).write_text(passing)
    with (tmp_path / "test_named.py").open("a") as named:
        named.write("def test_two():\n    assert not 1\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ORG_SHARD_REPORTS", str(tmp_path / "reports"))
    command = ["pytest", "-r", "fE"]
    command += ["test_named.py::test_one", "suite"]
    ran: list[list[str]] = []
    for k in (1, 2):
        monkeypatch.setenv("ORG_SHARD", f"{k}/2")
        handed = shard_runner.share(command, k, 2)
        done = subprocess.run(
            pytest_run.command(handed.command),
            env=env(),
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, done.stdout
        report = shard.recording("pytest", ".pytest.xml")
        assert report is not None
        ran.append(sorted(shard_times.pytest_report(report)))
    assert ran == [["suite/test_a.py", "test_named.py"], ["suite/test_b.py"]]


@pytest.mark.usefixtures("_own_environment")
@pytest.mark.parametrize(
    "verbosity",
    [
        "-v",
        "-vv",
        "-q",
        "-qq",
        "--verbosity=2",
        "--override-ini=verbosity_test_cases=2",
    ],
)
def test_a_commands_verbosity_leaves_its_listing_whole(
    verbosity: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The belt's pytest lists each file whatever the command prints (#3074)."""
    (tmp_path / "tests").mkdir()
    files = ["tests/test_a.py", "tests/test_b.py"]
    for name in files:
        (tmp_path / name).write_text("def test_it():\n    pass\n")
    reports = tmp_path / "reports"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ORG_SHARD_REPORTS", str(reports))
    command = ["pytest", verbosity, "tests"]
    handed: list[list[str]] = []
    for k in (1, 2):
        monkeypatch.setenv("ORG_SHARD", f"{k}/2")
        handed.append(shard_runner.share(command, k, 2).command)
    assert [argv[-1] for argv in handed] == [
        "--deselect=tests/test_b.py::",
        "--deselect=tests/test_a.py::",
    ]
    assert [(doc["ran"], doc["population"]) for doc in shard.load(reports)] == [
        (["tests/test_a.py"], files),
        (["tests/test_b.py"], files),
    ]


@pytest.mark.parametrize(
    "command",
    [
        pytest.param(["vitest", "run"], id="vitest"),
        pytest.param(["pytest", "tests"], id="pytest"),
        pytest.param(["go", "test", "./..."], id="go"),
    ],
)
def test_a_listing_that_names_no_unit_is_refused(
    command: list[str],
    runner: Runner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The listing exits 0 and names nothing: red, no report, nothing to run."""
    runner.enter(monkeypatch, "1/2", {"STUB_FILES": "", "STUB_PACKAGES": ""})
    with pytest.raises(findings.RefusedError) as refused:
        shard_runner.share(command, 1, 2)
    assert str(refused.value) == "the runner listed no unit to deal over 2 shards"
    assert not runner.reports.exists()


def test_the_pytest_listing_carries_every_belt_runs_arguments(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The listing is a belt pytest run: the belt's config and root, last."""
    listed = runner.base / "listed"
    fixture = {"STUB_FILES": " ".join(TEST_FILES), "STUB_LISTED": str(listed)}
    runner.enter(monkeypatch, "1/2", fixture)
    shard_runner.share(["pytest", "-q", "tests"], 1, 2)
    assert listed.read_text().split("\0") == [
        "-q",
        "tests",
        "--collect-only",
        "--verbosity=-1",
        *("-o", "verbosity_test_cases=-1"),
        *("-c", str(MISE / "pytest.toml")),
        *("--rootdir", str(runner.base)),
    ]


def test_the_pytest_listings_own_words_go_before_the_terminator(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After `--` pytest reads each as a path (#4037)."""
    listed = runner.base / "listed"
    fixture = {"STUB_FILES": "-odd.py", "STUB_LISTED": str(listed)}
    runner.enter(monkeypatch, "1/2", fixture)
    shard_runner.share(["pytest", "-q", "--", "-odd.py"], 1, 2)
    asked = ["-q", "--collect-only", "--verbosity=-1", "-o", "verbosity_test_cases=-1"]
    belts = ["-c", str(MISE / "pytest.toml"), "--rootdir", str(runner.base)]
    assert listed.read_text().split("\0") == [*asked, *belts, "--", "-odd.py"]


def test_pytest_records_nothing_where_the_row_does_not(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No reports directory: the other files deselected, no JUnit report."""
    runner.enter(monkeypatch, "1/2", {"STUB_FILES": " ".join(TEST_FILES)})
    monkeypatch.delenv(shard.REPORTS)
    handed = shard_runner.share(["pytest", "tests"], 1, 2)
    assert handed.command == [
        *("pytest", "tests"),
        "--deselect=tests/test_a.py::",
        "--deselect=tests/test_d.py::",
    ]


# Each adapter's share is the timed deal's (#2664): `tests/test_d.py`
# and `example.com/m/c` took most of the time, so each sits alone on
# shard 1, where a count deal would have put another beside it.
STORED = {
    "test:suite": {
        "tests/test_d.py": 9.0,
        "tests/test_a.py": 1.0,
        "tests/test_b.py": 1.0,
        "tests/sub/test_c.py": 1.0,
        "example.com/m/c": 9.0,
        "example.com/m/a": 1.0,
        "example.com/m/b": 1.0,
        "example.com/m/sub/d": 1.0,
    }
}


@pytest.mark.parametrize(
    ("command", "fixture", "first"),
    [
        pytest.param(
            ["pytest", "tests"],
            {"STUB_FILES": " ".join(TEST_FILES)},
            [
                *("pytest", "tests"),
                "--deselect=tests/sub/test_c.py::",
                "--deselect=tests/test_a.py::",
                "--deselect=tests/test_b.py::",
            ],
            id="pytest",
        ),
        pytest.param(
            ["go", "test", "./..."],
            {"STUB_PACKAGES": " ".join(PACKAGES)},
            ["go", "test", "example.com/m/c"],
            id="go",
        ),
    ],
)
def test_pytest_and_go_shares_are_the_timed_deals(
    command: list[str],
    fixture: dict[str, str],
    first: list[str],
    runner: Runner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The heaviest unit alone on shard 1, by the stored times."""
    times = runner.base / "shard-times.json"
    times.write_text(json.dumps(STORED))
    runner.enter(monkeypatch, "1/2", fixture)
    monkeypatch.delenv(shard.REPORTS)
    monkeypatch.setenv(shard.TIMES, str(times))
    assert shard_runner.share(command, 1, 2).command == first


def test_go_test_names_where_its_reader_writes(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A recording row hands `measured` the reader's file, beside its report."""
    runner.enter(monkeypatch, "1/2", {"STUB_PACKAGES": " ".join(PACKAGES)})
    handed = shard_runner.share(["go", "test", "./..."], 1, 2)
    assert handed.reader == shard.recording("go test", ".go.json")
    assert handed.env == {}


def test_go_test_starts_no_reader_where_the_row_does_not_record(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No reports directory: no reader."""
    runner.enter(monkeypatch, "1/2", {"STUB_PACKAGES": " ".join(PACKAGES)})
    monkeypatch.delenv(shard.REPORTS)
    assert shard_runner.share(["go", "test", "./..."], 1, 2).reader is None


def test_vitests_share_file_is_the_dealt_share_one_file_to_a_line(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The share's file and the durations' named; `ran` is the share.

    The file is beside the shard's report, its lines the deal with no
    trailing newline.
    """
    fixture = {"STUB_FILES": " ".join(FILES)}
    runner.enter(monkeypatch, "2/2", fixture)
    handed = shard_runner.share(["vitest", "run"], 2, 2)
    share = shard.recording("vitest", ".share")
    durations = shard.recording("vitest", ".vitest.json")
    assert handed.env == {
        "ORG_SHARD_SHARE": str(share),
        "ORG_SHARD_DURATIONS": str(durations),
    }
    assert share is not None
    dealt = shard.deal(sorted(FILES), 2, {})[1]
    assert share.read_text() == "\n".join(dealt)
    (report,) = shard.load(runner.reports)
    assert report["ran"] == dealt
    assert handed.command == ["vitest", "run", "--shard=2/2"]


def test_vitest_is_dealt_its_share_where_the_row_does_not_record(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No reports directory: the share still handed, from a scratch file.

    Every adapter takes the belt's one deal; only the durations are
    named where the row records.
    """
    runner.enter(monkeypatch, "1/2", {"STUB_FILES": " ".join(FILES)})
    monkeypatch.delenv(shard.REPORTS)
    handed = shard_runner.share(["vitest", "run"], 1, 2)
    assert handed.command == ["vitest", "run", "--shard=1/2"]
    assert list(handed.env) == ["ORG_SHARD_SHARE"]
    share = Path(handed.env["ORG_SHARD_SHARE"])
    assert share.read_text() == "\n".join(shard.deal(sorted(FILES), 2, {})[0])
    assert not runner.reports.exists()


def test_a_vitest_that_does_not_keep_its_share_is_red(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No sequencer reads the share: vitest's own slice is red, by name.

    Shard 1 of 2 is dealt e, src/a and src/c; vitest's sha1 slice is
    src/b, e and lib/d. Nothing is handed on, so nothing runs.
    """
    fixture = {"STUB_FILES": " ".join(FILES), "STUB_NO_SEQUENCER": "1"}
    runner.enter(monkeypatch, "1/2", fixture)
    with pytest.raises(findings.RefusedError) as refused:
        shard_runner.share(["vitest", "run"], 1, 2)
    assert str(refused.value) == (
        "vitest did not keep the share it was handed (its config names no"
        " sequencer that reads ORG_SHARD_SHARE); the files that differ:"
        " lib/d.test.ts, src/a.test.ts, src/b.test.ts, src/c.test.ts"
    )


def test_pytest_a_shard_dealt_nothing_runs_true(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One file on two shards: the second runs `true`, not every test."""
    runner.enter(monkeypatch, "2/2", {"STUB_FILES": TEST_FILES[0]})
    assert shard_runner.share(["pytest", "tests"], 2, 2).command == TRUE


@pytest.mark.parametrize("n", [2, 3])
def test_go_test_two_and_three_shards_run_the_suite_once(
    runner: Runner,
    n: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every package once, as reported."""
    fixture = {"STUB_PACKAGES": " ".join(PACKAGES)}
    shares: list[list[str]] = []
    for k in range(1, n + 1):
        runner.enter(monkeypatch, f"{k}/{n}", fixture)
        handed = shard_runner.share(["go", "test", "-run", "X", "./..."], k, n)
        shares.append(runner.share(handed.command, fixture))
    runner.whole(n, shares, PACKAGES)


@pytest.mark.parametrize("dash", ["-", "--"])
def test_flags_stay_and_patterns_become_packages(
    dash: str,
    runner: Runner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A valued flag's value is not a package; `-args` and after stay.

    go takes a flag by one dash or two, `-args` too.
    """
    runner.enter(monkeypatch, "1/2", {"STUB_PACKAGES": " ".join(PACKAGES)})
    command = ["go", "test", f"{dash}run", "X", "-v", "./..."]
    command += [f"{dash}args", "-x", "y"]
    assert shard_runner.share(command, 1, 2).command == [
        "go",
        "test",
        f"{dash}run",
        "X",
        "-v",
        "example.com/m/a",
        "example.com/m/c",
        f"{dash}args",
        "-x",
        "y",
    ]


def test_a_profile_rates_value_is_no_package(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each rate `go help testflag` names takes the next word as its value."""
    runner.enter(monkeypatch, "1/2", {"STUB_PACKAGES": " ".join(PACKAGES)})
    rates = ["-blockprofilerate", "1", "-memprofilerate", "2"]
    rates += ["-mutexprofilefraction", "3"]
    handed = shard_runner.share(["go", "test", *rates, "./..."], 1, 2)
    want = ["go", "test", *rates, "example.com/m/a", "example.com/m/c"]
    assert handed.command == want


def test_go_test_a_shard_dealt_nothing_runs_true(
    runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One package on two shards: the second runs `true`, not `go test .`."""
    runner.enter(monkeypatch, "2/2", {"STUB_PACKAGES": "example.com/m/a"})
    assert shard_runner.share(["go", "test", "./..."], 2, 2).command == TRUE


@pytest.mark.parametrize(
    ("line", "file"),
    [
        pytest.param("suite/test_a.py::test_it", "suite/test_a.py", id="per-test"),
        pytest.param("  <Function test_it>", "", id="indented"),
        pytest.param("3 tests collected in 0.12s", "", id="summary"),
        pytest.param("", "", id="blank"),
    ],
)
def test_each_listing_line_names_its_file(line: str, file: str) -> None:
    """Pytest's listing names a file per test, and no file on any other line."""
    assert shard_runner.listed(line) == file


@pytest.mark.parametrize(
    ("line", "file"),
    [
        pytest.param("suite/test_a.py::Cls::test_it", "suite/test_a.py", id="class"),
        pytest.param("  warned at a.py::b", "", id="indented-with-colons"),
    ],
)
def test_a_listing_line_names_the_file_before_its_first_test(
    line: str, file: str
) -> None:
    """A class's test names its file, and an indented line none."""
    assert shard_runner.listed(line) == file


class Handed(NamedTuple):
    """What an adapter makes of one command, for one shard."""

    # The command it hands on.
    share: list[str]
    # Its report's runner and scope.
    report: tuple[str, str]
    # Each listing's argv as the stand-in was handed it.
    lists: list[list[str]]


# The xunit1 report a recording pytest row is handed; <report> is its file.
JUNIT = ("--junitxml", "<report>", "-o", "junit_family=xunit1")

# What each adapter lists, hands on and reports, for shard 1/2.
REPORTED_ROWS = [
    pytest.param(
        ["vitest", "run", "--project", "unit"],
        Handed(
            ["vitest", "run", "--project", "unit", "--shard=1/2"],
            ("vitest", "--project unit"),
            [
                ["list", "--filesOnly", "--json", "--project", "unit"],
                [
                    *("list", "--filesOnly", "--json", "--project", "unit"),
                    "--shard=1/2",
                ],
            ],
        ),
        id="vitest",
    ),
    # What follows `--` is no option to vitest, a share among it (#4037).
    pytest.param(
        ["vitest", "run", "--project", "unit", "--", "src"],
        Handed(
            ["vitest", "run", "--project", "unit", "--shard=1/2", "--", "src"],
            ("vitest", "--project unit -- src"),
            [
                ["list", "--filesOnly", "--json", "--project", "unit", "--", "src"],
                [
                    *("list", "--filesOnly", "--json", "--project", "unit"),
                    *("--shard=1/2", "--", "src"),
                ],
            ],
        ),
        id="vitest-terminator",
    ),
    pytest.param(
        ["go", "test", "-tags", "pg", "--tags=x", "-v", "./a", "./b"],
        Handed(
            ["go", "test", "-tags", "pg", "--tags=x", "-v", "example.com/m/a"],
            ("go test", "./a ./b"),
            [["list", "-tags", "pg", "--tags=x", "-v", "./a", "./b"]],
        ),
        id="go-tags",
    ),
    # -C stays first, where go takes it; a package may exist only under
    # -race.
    pytest.param(
        ["go", "test", "-C", "sub", "-race", "./..."],
        Handed(
            ["go", "test", "-C", "sub", "-race", "example.com/m/a"],
            ("go test", "./..."),
            [["list", "-C", "sub", "-race", "./..."]],
        ),
        id="go-build-flags",
    ),
    # `go list` reads -json as its own output format.
    pytest.param(
        ["go", "test", "-json", "./..."],
        Handed(
            ["go", "test", "-json", "example.com/m/a"],
            ("go test", "./..."),
            [["list", "./..."]],
        ),
        id="go-json",
    ),
    # Two dashes and one; a value after `=`, itself holding one, is part
    # of its word; -run is the test's, which `go list` refuses.
    pytest.param(
        ["go", "test", "--ldflags=-X=m.v=1", "./a", "-run=X", "./b"],
        Handed(
            ["go", "test", "--ldflags=-X=m.v=1", "-run=X", "example.com/m/a"],
            ("go test", "./a ./b"),
            [["list", "--ldflags=-X=m.v=1", "./a", "./b"]],
        ),
        id="go-flag-spellings",
    ),
    pytest.param(
        ["go", "test"],
        Handed(["go", "test", "example.com/m/a"], ("go test", "."), [["list", "."]]),
        id="go-bare",
    ),
    pytest.param(
        ["pytest"],
        Handed(
            [
                "pytest",
                *JUNIT,
                "--deselect=tests/test_a.py::",
                "--deselect=tests/test_d.py::",
            ],
            ("pytest", ""),
            [],
        ),
        id="pytest-bare",
    ),
    pytest.param(
        ["pytest", "-k", "x", "tests"],
        Handed(
            [
                *("pytest", "-k", "x", "tests"),
                *JUNIT,
                "--deselect=tests/test_a.py::",
                "--deselect=tests/test_d.py::",
            ],
            ("pytest", "-k x tests"),
            [],
        ),
        id="pytest-arguments",
    ),
    pytest.param(
        ["pytest", "-k", "x", "tests/test_a.py", "tests/test_b.py"],
        Handed(
            [
                *("pytest", "-k", "x", "tests/test_a.py", "tests/test_b.py"),
                *JUNIT,
                "--deselect=tests/test_b.py::",
            ],
            ("pytest", "-k x tests/test_a.py tests/test_b.py"),
            [],
        ),
        id="pytest-paths",
    ),
    # What follows `--` is a path to pytest, whatever it is spelled like
    # (#4037).
    pytest.param(
        ["pytest", "-k", "x", "--", "tests/test_a.py", "tests/test_b.py"],
        Handed(
            [
                *("pytest", "-k", "x", *JUNIT, "--deselect=tests/test_b.py::"),
                *("--", "tests/test_a.py", "tests/test_b.py"),
            ],
            ("pytest", "-k x -- tests/test_a.py tests/test_b.py"),
            [],
        ),
        id="pytest-terminator",
    ),
]


@pytest.mark.parametrize(("command", "handed"), REPORTED_ROWS)
def test_each_adapter_reports_its_runner_and_scope(
    command: list[str],
    handed: Handed,
    runner: Runner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Shard 1/2: the command handed on, the report, and every listing."""
    listing = runner.base / "listing"
    runner.enter(
        monkeypatch,
        "1/2",
        {
            "STUB_FILES": " ".join(FILES if command[0] == "vitest" else TEST_FILES),
            "STUB_PACKAGES": "example.com/m/a example.com/m/b",
            "STUB_LISTED": str(listing),
        },
    )
    got_share = shard_runner.share(command, 1, 2).command
    report = str(shard.recording("pytest", ".pytest.xml"))
    assert [report if w == "<report>" else w for w in handed.share] == got_share
    (got,) = shard.load(runner.reports)
    assert (got["runner"], got["scope"]) == handed.report
    if handed.lists:
        said = listing.read_text().splitlines()
        assert handed.lists == [line.split("\0") for line in said]


def test_a_listing_that_fails_is_said_whole(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Its output, then its error; the refusal names the command and its exit."""
    runner.enter(monkeypatch, "1/2", {"STUB_FILES": " ".join(FILES), "STUB_FAIL": "1"})
    with pytest.raises(findings.RefusedError) as refused:
        shard_runner.share(["vitest"], 1, 2)
    assert str(refused.value) == (
        "`vitest list --filesOnly --json` failed (exit 1), so the share cannot be"
        " listed"
    )
    assert capfd.readouterr() == ("", "\\xff listed\nvitest broke\n")


def test_a_runner_that_is_not_there_is_refused_by_name() -> None:
    """A command whose program no PATH holds: the shell's status, no traceback."""
    with pytest.raises(findings.RefusedError) as refused:
        shard_runner.run_out(["no-such-runner", "list"], {"PATH": ""})
    assert (refused.value.subject, refused.value.status) == (
        "no-such-runner",
        support.NOT_FOUND,
    )


@pytest.mark.parametrize(
    ("listing", "why"),
    [
        pytest.param(
            b"error: x\n", "Expecting value: line 1 column 1 (char 0)", id="no JSON"
        ),
        pytest.param(b"[]", "the listing is not an object", id="listing"),
        pytest.param(b"{}", "rust-suites is not an object", id="suites"),
        pytest.param(b'{"rust-suites": {"b": 1}}', "b is not an object", id="suite"),
        pytest.param(
            b'{"rust-suites": {"b": {}}}', "testcases is not an object", id="cases"
        ),
        pytest.param(
            b'{"rust-suites": {"b": {"testcases": {"t": 1}}}}',
            "t is not an object",
            id="case",
        ),
        pytest.param(
            b'{"rust-suites": {"b": {"testcases": {"t": {}}}}}',
            "filter-match is not an object",
            id="match",
        ),
    ],
)
def test_a_nextest_listing_out_of_shape_is_refused_by_name(
    listing: bytes, why: str
) -> None:
    """Each level of `cargo nextest list`'s document, the command named."""
    with pytest.raises(findings.RefusedError) as caught:
        shard_runner.matching(listing)
    said = "`cargo nextest list --message-format json` is not nextest's listing"
    assert str(caught.value) == f"{said}: {why}"


@pytest.mark.parametrize(
    ("listing", "why"),
    [
        pytest.param(b"{}", "the listing is not a list", id="listing"),
        pytest.param(b"[3]", "listing[0] is not an object", id="entry"),
        pytest.param(b"[{}]", "listing[0].file is not a string", id="file"),
        pytest.param(
            rb'[{"file": "a\u0000b"}]', "listing[0].file is not a path", id="path"
        ),
    ],
)
def test_a_vitest_listing_out_of_shape_is_refused_by_name(
    listing: bytes, why: str
) -> None:
    """Each level of `vitest list --filesOnly --json`, read by name."""
    with pytest.raises(findings.RefusedError) as caught:
        shard_runner.vitest_files(listing)
    said = f"`vitest list --filesOnly --json` is not vitest's listing: {why}"
    assert str(caught.value) == said


@pytest.mark.parametrize(
    ("command", "listed"),
    [(["pytest"], " --collect-only "), (["go", "test"], "`go list .`")],
    ids=["pytest", "go test"],
)
def test_a_listing_that_is_not_utf8_is_refused(
    command: list[str], listed: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name no text spells: refused by the command, never a traceback."""

    def listing(argv: list[str], env: Mapping[str, str]) -> bytes:
        del argv, env
        return b"a\xff\n"

    monkeypatch.setattr(pytest_env, "python", lambda: sys.executable)
    monkeypatch.setattr(shard_runner, "run_out", listing)
    with pytest.raises(findings.RefusedError) as caught:
        shard_runner.share(command, 1, 2)
    said = str(caught.value)
    assert listed in said
    assert said.endswith("` did not print text: not UTF-8: byte 1 cannot be decoded")


def test_a_file_above_the_root_is_named_from_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A project outside the run's root: its file by `..`, not a refusal."""
    root = tmp_path / "app"
    root.mkdir()
    monkeypatch.chdir(root)
    listing = [{"file": str(tmp_path / "shared" / "a.test.ts")}]
    named = shard_runner.vitest_files(json.dumps(listing).encode())
    assert named == ["../shared/a.test.ts"]


def test_a_test_nextest_filters_out_is_no_item() -> None:
    """Only the tests whose filter matches are the population."""
    listing = {
        "rust-suites": {
            "b": {
                "testcases": {
                    "kept": {"filter-match": {"status": "matches"}},
                    "skipped": {"filter-match": {"status": "mismatch"}},
                }
            }
        }
    }
    assert shard_runner.matching(json.dumps(listing).encode()) == ["b kept"]


@pytest.mark.parametrize(
    ("command", "population"),
    [
        (["vitest", "run"], FILES),
        (["pytest", "tests"], TEST_FILES),
        (["go", "test", "./..."], PACKAGES),
    ],
    ids=["vitest", "pytest", "go"],
)
def test_a_listing_runs_in_the_environment_the_command_will_run_in(
    command: list[str],
    population: list[str],
    runner: Runner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What is listed is there alone, and not in this process's own (#3390).

    nextest's is held by its build directory, in test_measured.py.
    """
    runner.enter(monkeypatch, "1/2", {})
    held = " ".join(population)
    env = os.environ | {"STUB_FILES": held, "STUB_PACKAGES": held}
    shard_runner.share(command, 1, 2, env)
    (report,) = shard.load(runner.reports)
    assert report["population"] == sorted(population)
