"""Each runner `measured` shards is handed its share in its own terms (#2160).

belt/shard_runner.py turns ORG_SHARD=k/n into vitest's `--shard`,
nextest's `--partition slice:`, a share of pytest's test files (#2177)
and a share of `go test`'s packages. These rows call the adapter in
process against stand-ins on PATH that keep each runner's measured
split contract (the owner's ruling on #2160, the measurements recorded
there):

    vitest   k from 1; files sorted by sha1 of "/<root-relative path>",
             cut in contiguous slices, the first N mod n one longer;
             k < 1, k > n and n above the file count exit 1.
    nextest  `slice:k/n`, k from 1: every matching test, by binary then
             name, dealt round-robin.
    pytest   no shard of its own; `--collect-only -q` prints one
             `file::test` line per test, and a run runs the files it
             is given.
    go       no shard of its own; `go list` prints import paths sorted,
             and `go test` runs the packages it is given.

Each stand-in's `run` runs its own share by that contract and records
it, so a row holds the adapter's report to what the runner ran, and the
shards' union to the whole suite with nothing twice; each records the
listings it was asked for, so a row holds the adapter's argv too. The real runners
are proven in the first consumer's own gate (monumental-archive#523).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import decoded, shard, shard_runner
from belt.testing.typed_pytest import fixture
from belt.tree import MISE, ROOT

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests import support


# The stand-ins, one Python script per runner. Each reads its fixture
# from the environment and writes what its `run` ran to STUB_RAN.
# Every stand-in but pytest's appends each listing's argv to STUB_LISTED,
# one listing a line, its words NUL-separated.
VITEST = r"""
import hashlib, os, sys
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
    order = sorted(files, key=lambda f: hashlib.sha1(("/" + f).encode()).hexdigest())
    base, extra = divmod(len(order), n)
    if extra >= k:
        start, end = (base + 1) * (k - 1), (base + 1) * k
    else:
        start = extra * (base + 1) + (k - extra - 1) * base
        end = start + base
    return order[start:end]
if args[0] == "list":
    listed()
    print("\n".join(sorted(share())))
elif args[0] == "run":
    with open(os.environ["STUB_RAN"], "a") as out:
        out.write("".join(f"{f}\n" for f in share()))
"""

NEXTEST = r"""
import json, os, sys
tests = [line.split(" ", 1) for line in os.environ["STUB_TESTS"].split("\n") if line]
args = sys.argv[1:]
assert args[0] == "nextest", args
order = sorted((b, t) for b, t in tests)
def listed():
    if "STUB_LISTED" in os.environ:
        with open(os.environ["STUB_LISTED"], "a") as out:
            out.write("\0".join(args) + "\n")
if args[1] == "list":
    listed()
    suites = {}
    for b, t in tests:
        cases = suites.setdefault(b, {"testcases": {}})["testcases"]
        cases[t] = {"filter-match": {"status": "matches"}}
    print(json.dumps({"rust-suites": suites}))
elif args[1] == "run":
    at = args.index("--partition")
    kind, spec = args[at + 1].split(":")
    assert kind == "slice", kind
    k, n = (int(x) for x in spec.split("/"))
    with open(os.environ["STUB_RAN"], "a") as out:
        out.write("".join(f"{b} {t}\n" for b, t in order[k - 1 :: n]))
"""

PYTEST = r"""
import os, sys
files = os.environ["STUB_FILES"].split()
args = sys.argv[1:]
given = [a for a in args if not a.startswith("-") and (a in files or a == "tests")]
if "--collect-only" in args:
    if "STUB_LISTED" in os.environ:
        with open(os.environ["STUB_LISTED"], "w") as listed:
            listed.write("\0".join(args))
    chosen = [
        f
        for f in files
        if not given or any(f == g or f.startswith(g + "/") for g in given)
    ]
    print("".join(f"{f}::test_one\n{f}::test_two\n" for f in chosen), end="")
    print(f"\n{2 * len(chosen)} tests collected in 0.01s")
else:
    with open(os.environ["STUB_RAN"], "a") as out:
        out.write("".join(f"{f}\n" for f in given))
        out.write("argv " + " ".join(args) + "\n")
"""

# `python3 -m pytest`, handed to the pytest stand-in beside it.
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
USAGE = 2


def words(out: str) -> list[str]:
    """Read the adapter's command, NUL-separated on its stdout.

    Returns:
        Its words.

    """
    return [w for w in out.split("\0") if w]


def argv_of(*text: str) -> list[str]:
    """Spell a command a row expects.

    Returns:
        Its words.

    """
    return list(text)


def vitest_key(path: str) -> str:
    """Sort a file as vitest's sequencer does: sha1 of its root-relative path.

    Returns:
        The hex digest.

    """
    return hashlib.sha1(f"/{path}".encode(), usedforsecurity=False).hexdigest()


class Runner:
    """A stand-in on PATH, the adapter run against it shard by shard."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Make the stand-ins' directory and the reports directory."""
        self.make_env = env
        self.base = tmp_path
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.reports = self.base / "reports"
        self.ran = self.base / "ran"
        stubs = (
            ("vitest", VITEST),
            ("cargo", NEXTEST),
            ("pytest", PYTEST),
            ("python3", PYTHON3),
            ("go", GO),
        )
        for name, body in stubs:
            stub = self.bin / name
            stub.write_text(f"#!{sys.executable}\n{body}")
            stub.chmod(0o755)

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
        monkeypatch.chdir(self.base)

    def share(self, argv: list[str], fixture: dict[str, str]) -> list[str]:
        """Run what the adapter printed for one shard, as the gate's rows do.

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
        want: list[str] = sorted(population)
        assert want == ran
        none: list[str] = []
        assert none == shard.union(shard.load(self.reports), {"test:suite": n})
        reported: dict[int, list[str]] = {}
        for doc in shard.load(self.reports):
            k = decoded.as_int(doc.get("shard"), "shard")
            items = decoded.as_array(doc.get("ran"), "ran")
            reported[k] = sorted(decoded.as_str(i, "ran") for i in items)
        mine = {k: sorted(share) for k, share in enumerate(shares, 1) if share}
        kept: dict[int, list[str]] = {k: v for k, v in reported.items() if v}
        assert mine == kept


@fixture
def runner(tmp_path: Path, env: support.Env) -> Runner:
    """Give each row its own Runner.

    Returns:
        The row's Runner.

    """
    return Runner(tmp_path, env=env)


FILES = [
    "src/a.test.ts",
    "src/b.test.ts",
    "src/c.test.ts",
    "lib/d.test.ts",
    "e.test.ts",
]


@pytest.mark.parametrize("n", [2, 3])
def test_two_and_three_shards_run_the_suite_once(
    runner: Runner,
    n: int,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """1/2 and 2/2, then 1/3 to 3/3: every file once, as reported."""
    for old in runner.reports.glob("*") if runner.reports.is_dir() else []:
        old.unlink()
    fixture = {"STUB_FILES": " ".join(FILES)}
    shares: list[list[str]] = []
    for k in range(1, n + 1):
        runner.enter(monkeypatch, f"{k}/{n}", fixture)
        status = shard_runner.main(["--", "vitest", "run", "src"])
        out, err = capfd.readouterr()
        assert status == 0, err
        shares.append(runner.share(words(out), fixture))
    runner.whole(n, shares, FILES)


def test_the_contract_the_stand_in_keeps(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The first N mod n slices are one longer, in sha1 order."""
    order = sorted(FILES, key=vitest_key)
    shares: list[list[str]] = []
    for k in range(1, 2 + 1):
        runner.enter(monkeypatch, f"{k}/{2}", {"STUB_FILES": " ".join(FILES)})
        status = shard_runner.main(["--", "vitest", "run"])
        out, err = capfd.readouterr()
        assert status == 0, err
        shares.append(runner.share(words(out), {"STUB_FILES": " ".join(FILES)}))
    want: list[list[str]] = [sorted(order[:3]), sorted(order[3:])]
    got: list[list[str]] = [sorted(s) for s in shares]
    assert want == got


def test_the_command_gains_the_flag(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`run` and the repository's own arguments kept, `--shard` appended."""
    runner.enter(monkeypatch, "2/2", {"STUB_FILES": " ".join(FILES)})
    status = shard_runner.main(["--", "vitest", "--project", "unit"])
    out, err = capfd.readouterr()
    assert status == 0, err
    want: list[str] = ["vitest", "run", "--project", "unit", "--shard=2/2"]
    assert want == words(out)


def test_more_shards_than_files_is_red(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """More shards than files: vitest refuses, so the adapter is red, by name."""
    runner.enter(monkeypatch, "1/9", {"STUB_FILES": " ".join(FILES)})
    status = shard_runner.main(["--", "vitest", "run"])
    err = capfd.readouterr().err
    assert status == 1
    assert "--shard <count> must be a smaller than count of test files" in err
    assert "so the share cannot be listed" in err


TESTS = [
    "crate::a t_one",
    "crate::a t_two",
    "crate::b t_one",
    "crate$bin t_three",
    "crate::a t_four",
]


@pytest.mark.parametrize("n", [2, 3])
def test_nextest_two_and_three_shards_run_the_suite_once(
    runner: Runner,
    n: int,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every test once, across binaries, as reported."""
    for old in runner.reports.glob("*") if runner.reports.is_dir() else []:
        old.unlink()
    fixture = {"STUB_TESTS": "\n".join(TESTS)}
    shares: list[list[str]] = []
    for k in range(1, n + 1):
        runner.enter(monkeypatch, f"{k}/{n}", fixture)
        status = shard_runner.main(["--", "cargo", "nextest", "run", "--workspace"])
        out, err = capfd.readouterr()
        assert status == 0, err
        shares.append(runner.share(words(out), fixture))
    runner.whole(n, shares, TESTS)


def test_the_command_gains_the_partition(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--partition slice:k/n`, after the repository's own arguments."""
    runner.enter(monkeypatch, "1/2", {"STUB_TESTS": "\n".join(TESTS)})
    status = shard_runner.main(["--", "cargo", "nextest", "run", "-p", "x"])
    out, err = capfd.readouterr()
    assert status == 0, err
    want: list[str] = [
        "cargo",
        "nextest",
        "run",
        "-p",
        "x",
        "--partition",
        "slice:1/2",
    ]
    assert want == words(out)


def test_a_shard_dealt_nothing_runs_true(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two tests on three shards: the third runs `true`, never exit 4."""
    runner.enter(monkeypatch, "3/3", {"STUB_TESTS": "\n".join(TESTS[:2])})
    status = shard_runner.main(["--", "cargo", "nextest", "run"])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert words(out) == TRUE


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
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each shard runs its own files; together, every file once."""
    fixture = {"STUB_FILES": " ".join(TEST_FILES)}
    command = ["pytest", "-c", "mise/pytest.toml", "-n", "auto", "tests"]
    shares: list[list[str]] = []
    for k in range(1, n + 1):
        runner.enter(monkeypatch, f"{k}/{n}", fixture)
        status = shard_runner.main(["--", *command])
        out, err = capfd.readouterr()
        assert status == 0, err
        shares.append(runner.share(words(out), fixture))
    runner.whole(n, shares, TEST_FILES)
    assert shares[0] == sorted(TEST_FILES)[::n]


def test_options_stay_and_paths_become_files(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A valued option's value is not a path; the paths become the share."""
    runner.enter(monkeypatch, "1/2", {"STUB_FILES": " ".join(TEST_FILES)})
    status = shard_runner.main([
        "--",
        "python3",
        "-m",
        "pytest",
        "-c",
        "cfg.toml",
        "--durations=10",
        "tests",
    ])
    out, err = capfd.readouterr()
    assert status == 0, err
    want: list[str] = [
        "python3",
        "-m",
        "pytest",
        "-c",
        "cfg.toml",
        "--durations=10",
        "tests/sub/test_c.py",
        "tests/test_b.py",
    ]
    assert want == words(out)


def test_the_pytest_listing_carries_every_belt_runs_arguments(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The listing is a belt pytest run: the belt's config, root and tree, last."""
    listed = runner.base / "listed"
    fixture = {"STUB_FILES": " ".join(TEST_FILES), "STUB_LISTED": str(listed)}
    runner.enter(monkeypatch, "1/2", fixture)
    status = shard_runner.main(["--", "pytest", "-q", "tests"])
    assert status == 0, capfd.readouterr().err
    assert listed.read_text().split("\0") == [
        "-q",
        "tests",
        "--collect-only",
        "-q",
        *("-c", str(MISE / "pytest.toml")),
        *("--rootdir", str(runner.base)),
        *("-o", f"pythonpath={ROOT}"),
    ]


def test_pytest_a_shard_dealt_nothing_runs_true(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """One file on two shards: the second runs `true`, not every test."""
    runner.enter(monkeypatch, "2/2", {"STUB_FILES": TEST_FILES[0]})
    status = shard_runner.main(["--", "pytest", "tests"])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert words(out) == TRUE


@pytest.mark.parametrize("n", [2, 3])
def test_go_test_two_and_three_shards_run_the_suite_once(
    runner: Runner,
    n: int,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every package once, as reported."""
    for old in runner.reports.glob("*") if runner.reports.is_dir() else []:
        old.unlink()
    fixture = {"STUB_PACKAGES": " ".join(PACKAGES)}
    shares: list[list[str]] = []
    for k in range(1, n + 1):
        runner.enter(monkeypatch, f"{k}/{n}", fixture)
        status = shard_runner.main(["--", "go", "test", "-run", "X", "./..."])
        out, err = capfd.readouterr()
        assert status == 0, err
        shares.append(runner.share(words(out), fixture))
    runner.whole(n, shares, PACKAGES)


def test_flags_stay_and_patterns_become_packages(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A valued flag's value is not a package; `-args` and after stay."""
    runner.enter(monkeypatch, "1/2", {"STUB_PACKAGES": " ".join(PACKAGES)})
    status = shard_runner.main([
        "--",
        "go",
        "test",
        "-run",
        "X",
        "-v",
        "./...",
        "-args",
        "-x",
    ])
    out, err = capfd.readouterr()
    assert status == 0, err
    want: list[str] = [
        "go",
        "test",
        "-run",
        "X",
        "-v",
        "example.com/m/a",
        "example.com/m/c",
        "-args",
        "-x",
    ]
    assert want == words(out)


def test_go_test_a_shard_dealt_nothing_runs_true(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """One package on two shards: the second runs `true`, not `go test .`."""
    runner.enter(monkeypatch, "2/2", {"STUB_PACKAGES": "example.com/m/a"})
    status = shard_runner.main(["--", "go", "test", "./..."])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert words(out) == TRUE


def test_no_adapter_passes_through(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A setup line under a shard: unchanged, no report."""
    runner.enter(monkeypatch, "1/2", {})
    status = shard_runner.main(["--", "python3", "setup.py"])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert argv_of("python3", "setup.py") == words(out)
    assert not runner.reports.exists()


def test_no_shard_passes_through(
    runner: Runner, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """ORG_SHARD empty: the vitest run as given."""
    runner.enter(monkeypatch, "", {"STUB_FILES": "a"})
    status = shard_runner.main(["--", "vitest", "run"])
    out = capfd.readouterr().out
    assert status == 0
    assert argv_of("vitest", "run") == words(out)


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(
            [],
            "belt shard-runner: error: the following arguments are required: COMMAND",
            id="nothing",
        ),
    ],
)
def test_usage(argv: list[str], error: str, capfd: pytest.CaptureFixture[str]) -> None:
    """No `--`: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        shard_runner.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt shard-runner "), err
    assert err.splitlines()[-1] == error


@pytest.mark.parametrize(
    ("line", "file"),
    [
        pytest.param("suite/test_a.py::test_it", "suite/test_a.py", id="per-test"),
        pytest.param("suite/test_b.py: 2", "suite/test_b.py", id="per-file"),
        pytest.param("  <Function test_it>", "", id="indented"),
        pytest.param("3 tests collected in 0.12s", "", id="summary"),
        pytest.param("", "", id="blank"),
    ],
)
def test_each_listing_line_names_its_file(line: str, file: str) -> None:
    """Pytest's listing names a file per test, or per file under `-qq`."""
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

    # The command it prints.
    share: list[str]
    # Its report's runner and scope.
    report: tuple[str, str]
    # Each listing's argv as the stand-in was handed it.
    lists: list[list[str]]


# What each adapter lists, hands on and reports, for shard 1/2.
REPORTED_ROWS = [
    pytest.param(
        ["vitest", "run", "--project", "unit"],
        Handed(
            ["vitest", "run", "--project", "unit", "--shard=1/2"],
            ("vitest", "--project unit"),
            [
                ["list", "--filesOnly", "--project", "unit"],
                ["list", "--filesOnly", "--project", "unit", "--shard=1/2"],
            ],
        ),
        id="vitest",
    ),
    pytest.param(
        ["cargo", "nextest", "run", "-p", "x"],
        Handed(
            ["cargo", "nextest", "run", "-p", "x", "--partition", "slice:1/2"],
            ("nextest", "-p x"),
            [["nextest", "list", "-p", "x", "--message-format", "json"]],
        ),
        id="nextest",
    ),
    pytest.param(
        ["go", "test", "-tags", "pg", "--tags=x", "-v", "./a", "./b"],
        Handed(
            ["go", "test", "-tags", "pg", "--tags=x", "-v", "example.com/m/a"],
            ("go test", "./a ./b"),
            [["list", "-tags", "pg", "--tags=x", "./a", "./b"]],
        ),
        id="go-tags",
    ),
    pytest.param(
        ["go", "test"],
        Handed(["go", "test", "example.com/m/a"], ("go test", "."), [["list", "."]]),
        id="go-bare",
    ),
    pytest.param(
        ["python3", "-m", "pytest"],
        Handed(
            ["python3", "-m", "pytest", "tests/sub/test_c.py", "tests/test_b.py"],
            ("pytest", ""),
            [],
        ),
        id="python-m-pytest-bare",
    ),
    pytest.param(
        ["pytest", "-k", "x", "tests/test_a.py", "tests/test_b.py"],
        Handed(
            ["pytest", "-k", "x", "tests/test_a.py"],
            ("pytest", "tests/test_a.py tests/test_b.py"),
            [],
        ),
        id="pytest-paths",
    ),
]


@pytest.mark.parametrize(("command", "handed"), REPORTED_ROWS)
def test_each_adapter_reports_its_runner_and_scope(
    command: list[str],
    handed: Handed,
    runner: Runner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Shard 1/2: the command handed on, the report, and every listing."""
    listing = runner.base / "listing"
    runner.enter(
        monkeypatch,
        "1/2",
        {
            "STUB_FILES": " ".join(FILES if command[0] == "vitest" else TEST_FILES),
            "STUB_TESTS": "\n".join(TESTS),
            "STUB_PACKAGES": "example.com/m/a example.com/m/b",
            "STUB_LISTED": str(listing),
        },
    )
    status = shard_runner.main(["--", *command])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert handed.share == words(out)
    (got,) = shard.load(runner.reports)
    assert (got["runner"], got["scope"]) == handed.report
    if handed.lists:
        said = listing.read_text().splitlines()
        assert handed.lists == [line.split("\0") for line in said]


@pytest.mark.parametrize(
    "command",
    [
        pytest.param(["make", "test"], id="test-not-after-go"),
        pytest.param(["echo", "vitest"], id="vitest-not-launched"),
        pytest.param(["cargo", "test", "--workspace"], id="cargo-not-nextest"),
        pytest.param(["cargo", "nextest", "archive"], id="nextest-not-run"),
        pytest.param(["pypy3", "-m", "pytest", "tests"], id="not-a-python"),
    ],
)
def test_a_command_no_adapter_names_passes_through(
    command: list[str],
    runner: Runner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Under a shard: unchanged, nothing started and no report."""
    runner.enter(monkeypatch, "1/2", {})
    status = shard_runner.main(["--", *command])
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert command == words(out)
    assert not runner.reports.exists()


def test_a_listing_that_fails_is_said_whole(
    runner: Runner,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Its output, then its error, then the finding: exit 1, nothing printed."""
    runner.enter(monkeypatch, "1/2", {"STUB_FILES": " ".join(FILES), "STUB_FAIL": "1"})
    as_task("test:suite")
    status = shard_runner.main(["--", "vitest"])
    assert status == 1
    said = (
        "� listed\nvitest broke\n"
        "test:suite: `vitest list --filesOnly` failed (exit 1),"
        " so the share cannot be listed\n"
    )
    assert capfd.readouterr() == ("", said)


@pytest.mark.parametrize(
    ("listing", "message"),
    [
        pytest.param(b"[]", "nextest list is not an object", id="listing"),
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
    listing: bytes, message: str
) -> None:
    """Each level of `cargo nextest list`'s document, read by name."""
    with pytest.raises(decoded.UndecodableError) as caught:
        shard_runner.matching(listing)
    assert str(caught.value) == message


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


def test_usage_names_the_command(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        shard_runner.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (HELP, "")


HELP = (
    "usage: belt shard-runner [-h] COMMAND [COMMAND ...]\n"
    "\n"
    "Print the command with this shard's share, NUL-separated\n"
    "\n"
    "positional arguments:\n"
    "  COMMAND     after --: the command and its arguments\n"
    "\n"
    "options:\n"
    "  -h, --help  show this help message and exit\n"
)
