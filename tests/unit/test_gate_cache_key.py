"""The gate's tool cache keeps mise-action's name and adds the belt (#1406, #1414).

The fixture is not written by hand: the key below is the one mise-action
v5.2.7 logged restoring the canon's own gate on main, run 44151533572 at
d46ae3b (2026-11-17), and the hash is that commit's mise/config.toml then
mise.toml, digested as @actions/glob does — reproduced before this was
written. #1414 appends the belt lockfile's digest to that key; the rows
hold both halves. #3158 digests the mise configs in the belt, another
digest over the same files, and names the lazy mutation tools last.
#1864 adds the cargo caches' compiler digest, read from `rustc -vV`;
#2045 the digest of every other input that decides what the cargo caches
hold.
"""

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, override

import pytest

from belt import findings, gate_cache_key, launcher
from belt.tree import ROOT
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from tests.support import standins


LOGGED = (
    "mise-v2-linux-x64-ubuntu26-2026.11.6-p692-"
    "603294384eb88f9566d4631a33547c8f7b916d5edf000a69b2836d3af20d0ca8"
)
HASH = LOGGED.rsplit("-", 1)[1]
# 2026-11-17T18:47:13Z, when the run restored it.
WHEN = 1794941233.0
BELT = "b" * 64
RUNNER = {"ImageOS": "ubuntu26", "HOME": "/home/runner"}
# Where mise keeps its data on the runner, and its answer saying so.
DATA = "/home/runner/.local/share/mise"
DOCTOR = json.dumps({"dirs": {"data": DATA}, "errors": []})


def facts(
    version: str = "2026.11.6", now: float = WHEN, tools: tuple[str, ...] = ()
) -> gate_cache_key.Facts:
    """Give the logged run's facts, one of them moved.

    Returns:
        The facts.

    """
    return gate_cache_key.Facts(version, "linux-x64", now, HASH, BELT, tools, DATA)


# The key has the action's parts, in its order.
def test_the_logged_key() -> None:
    """Run 44151533572's inputs render the key it restored, then the belt."""
    out = gate_cache_key.names(
        "mise-v2",
        RUNNER,
        facts(),
    )
    assert f"{LOGGED}-b{BELT}" == out["key"]


def test_the_path_is_mises_data_dir() -> None:
    """The path list is part of the cache version: mise's word, unchanged."""
    out = gate_cache_key.names(
        "mise-v2",
        RUNNER,
        facts(),
    )
    assert out["dir"] == DATA


# A mise asked where its directories are: each file beside it is a part
# of its answer.
MISE = f"""#!{sys.executable}
import pathlib, sys
here = pathlib.Path(__file__).parent
if sys.argv[1:] != ["doctor", "-J"]:
    sys.exit(9)
sys.stdout.write((here / "answer").read_text())
sys.stderr.write((here / "said").read_text())
sys.exit(int((here / "status").read_text()))
"""


def doctor(
    store: standins.Store,
    directory: Path,
    answer: str,
    *,
    said: str = "",
    status: int = 0,
) -> None:
    """Stand in for mise in `directory`, asked where its directories are."""
    (directory / "answer").write_text(answer)
    (directory / "said").write_text(said)
    (directory / "status").write_text(str(status))
    store.plant(directory / "mise", MISE)


@pytest.mark.parametrize("status", [0, 1], ids=["every tool installed", "a cold run"])
@pytest.mark.parametrize("data", [DATA, "D:\\mise"], ids=["linux", "windows"])
def test_the_data_directory_is_the_one_mise_reports(
    data: str,
    status: int,
    tmp_path: Path,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As mise spells it, and whatever mise's exit status (#3303).

    `mise doctor` exits 1 where a pinned tool is not installed.
    """
    monkeypatch.setenv("PATH", str(tmp_path))
    doctor(store, tmp_path, json.dumps({"dirs": {"data": data}}), status=status)
    assert gate_cache_key.data_dir() == data


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ("", "Expecting value: line 1 column 1 (char 0)"),
        ("[]", "the answer is not an object"),
        ("{}", "dirs is not an object"),
        ('{"dirs": {}}', "dirs.data is not a string"),
    ],
    ids=["nothing", "a list", "no directories", "no data directory"],
)
def test_a_mise_that_cannot_answer_is_refused(
    answer: str,
    why: str,
    tmp_path: Path,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refused in the decoder's words, with what mise said under them."""
    monkeypatch.setenv("PATH", str(tmp_path))
    doctor(store, tmp_path, answer, said="mise: a config is not trusted\nmise: exit\n")
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_cache_key.data_dir()
    assert str(caught.value) == (
        f"`mise doctor -J` did not name mise's data directory: {why}"
    )
    assert caught.value.detail == ("mise: a config is not trusted", "mise: exit")


def test_no_mise_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No mise on PATH: the system's words, under the question's name."""
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_cache_key.data_dir()
    assert str(caught.value) == (
        "`mise doctor -J` could not run: [Errno 2] No such file or directory: 'mise'"
    )


def test_the_fallback_stops_before_the_version() -> None:
    """A mise bump still restores the previous tools."""
    out = gate_cache_key.names(
        "mise-v2",
        RUNNER,
        facts(version="2026.12.0"),
    )
    assert out["prefix"] == "mise-v2-linux-x64-ubuntu26-"
    assert LOGGED.startswith(out["prefix"])


def test_a_new_name_shares_no_prefix() -> None:
    """The hand-moved name (#1165) still invalidates everything."""
    out = gate_cache_key.names(
        "mise-v3",
        RUNNER,
        facts(),
    )
    assert not LOGGED.startswith(out["prefix"])


def test_the_period_rolls_every_thirty_days() -> None:
    """The action's cache_max_age_days default is in the key."""
    later = WHEN + gate_cache_key.PERIOD_SECONDS
    out = gate_cache_key.names(
        "mise-v2",
        RUNNER,
        facts(now=later),
    )
    assert "-p693-" in out["key"]


def test_no_image() -> None:
    """A missing ImageOS renders as the action does."""
    env = {"HOME": "/h"}
    out = gate_cache_key.names("mise-v2", env, facts())
    assert f"mise-v2-linux-x64-self-hosted-2026.11.6-p692-{HASH}-b{BELT}" == out["key"]


def test_mise_env_joins_with_dashes() -> None:
    """MISE_ENV's commas become dashes, after the version."""
    env = {**RUNNER, "MISE_ENV": "ci,linux"}
    out = gate_cache_key.names("mise-v2", env, facts())
    assert "-2026.11.6-ci-linux-p692-" in out["key"]


def test_the_mutation_tools_end_the_key() -> None:
    """Each tool the cache holds, after the belt's digest (#3158)."""
    out = gate_cache_key.names("mise-v2", RUNNER, facts(tools=("a:b", "c:d/e")))
    assert out["key"] == f"{LOGGED}-b{BELT}-a:b-c:d/e"
    assert out["mutation-tools"] == "a:b c:d/e"
    assert out["prefix"] == "mise-v2-linux-x64-ubuntu26-"


# The version and target are read, never assumed.
def test_one_version() -> None:
    """Every pin agrees: that is the version."""
    text = "        with:\n          version: 2026.11.6\n" * 3
    assert gate_cache_key.mise_version(text) == "2026.11.6"


def test_disagreeing_pins_are_red() -> None:
    """Two versions would name a cache the install does not make."""
    text = "          version: 2026.11.6\n          version: 2026.11.5\n"
    with pytest.raises(
        findings.RefusedError, match=r"found \['2026.11.5', '2026.11.6'\]"
    ):
        gate_cache_key.mise_version(text)


def test_no_pin_is_red() -> None:
    """No pin names nothing."""
    with pytest.raises(findings.RefusedError, match="found none"):
        gate_cache_key.mise_version("jobs: {}\n")


def test_targets() -> None:
    """Node's names for the runner's machines."""
    assert gate_cache_key.target("Linux", "x86_64") == "linux-x64"
    assert gate_cache_key.target("Darwin", "arm64") == "macos-arm64"


def test_windows_on_amd64_is_windows_x64() -> None:
    """As Python names the machine there, in capitals (#3303)."""
    assert gate_cache_key.target("Windows", "AMD64") == "windows-x64"


@pytest.mark.parametrize(
    ("system", "machine"),
    [("FreeBSD", "x86_64"), ("Linux", "riscv64")],
    ids=["an unknown system", "an unknown machine"],
)
def test_either_half_unknown_is_no_target(system: str, machine: str) -> None:
    """A known system on an unknown machine is no target, nor the reverse."""
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_cache_key.target(system, machine)
    assert str(caught.value) == f"no mise-action target for {system}/{machine}"


# A caller's repository, and the digest of its mise configs (#3158).
CALLER = {"mise.toml": '[tools]\ngo = "1.27.5"\n', "README.md": "words\n"}
CALLER_CONFIG = hashlib.sha256(
    b"mise.toml\0"
    + hashlib.sha256(CALLER["mise.toml"].encode()).hexdigest().encode()
    + b"\n"
).hexdigest()
LOCK = """[[tools.ruff]]
version = "{}"
backend = "aqua:astral-sh/ruff"
"""
CONFIG = """[tools]
ruff = "0.17.4"

[tasks."lint:python"]
run = "{}"
"""


@pytest.fixture
def runner(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    env: support.Env,
    store: standins.Store,
) -> Path:
    """Stand in the gate's runner: its environment, its machine, its outputs.

    It works in a caller's repository, whose one mise config is tracked.

    Returns:
        The GITHUB_OUTPUT file the workflow reads.

    """
    out = tmp_path / "out"
    out.touch()
    given = env()
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in {**RUNNER, "GITHUB_OUTPUT": str(out)}.items():
        monkeypatch.setenv(name, value)

    def system() -> str:
        return "Linux"

    def machine() -> str:
        return "x86_64"

    monkeypatch.setattr(platform, "system", system)
    monkeypatch.setattr(platform, "machine", machine)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "git"))
    doctor(store, tmp_path / "git", DOCTOR)
    monkeypatch.chdir(git_tree(tmp_path / "caller", CALLER, given))
    return out


def canon(root: Path, ruff: str = "0.17.4", body: str = "ruff check") -> Path:
    """Write a canon tree: the pin in ci.yml, a belt lockfile and config.

    Returns:
        The tree's root.

    """
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / "mise").mkdir()
    ci = root / ".github" / "workflows" / "ci.yml"
    ci.write_text("          version: 2026.11.6\n")
    (root / "mise" / "mise.lock").write_text(LOCK.format(ruff))
    (root / "mise" / "config.toml").write_text(CONFIG.format(body))
    return root


def outputs(written: str) -> dict[str, str]:
    """Read what a step wrote to GITHUB_OUTPUT, the last line of a name winning.

    Returns:
        Each `name=value` line, by name.

    """
    out: dict[str, str] = {}
    for line in written.splitlines():
        name, _, value = line.partition("=")
        out[name] = value
    return out


# The workflow reads three outputs.
def test_writes_the_outputs(runner: Path, tmp_path: Path) -> None:
    """key, prefix, dir and mutation-tools land in GITHUB_OUTPUT."""
    tree = canon(tmp_path / "canon")
    status = launcher.ended(
        lambda: gate_cache_key.main(["tool", "mise-v2", str(tree)], now=WHEN)
    )
    got = outputs(runner.read_text())
    belt = hashlib.sha256((tree / "mise" / "mise.lock").read_bytes()).hexdigest()
    assert status == 0
    assert got["key"] == f"{LOGGED.removesuffix(HASH)}{CALLER_CONFIG}-b{belt}"
    assert not got["mutation-tools"]
    assert got["prefix"] == "mise-v2-linux-x64-ubuntu26-"
    assert got["dir"] == DATA


class WindowsEnviron(Mapping[str, str]):
    """Stand in for `os.environ` on Windows: names upper-cased, found in any case."""

    def __init__(self, given: Mapping[str, str]) -> None:
        """Keep each name in capitals."""
        self.held = {name.upper(): value for name, value in given.items()}

    @override
    def __getitem__(self, name: str) -> str:
        return self.held[name.upper()]

    @override
    def __iter__(self) -> Iterator[str]:
        return iter(self.held)

    @override
    def __len__(self) -> int:
        return len(self.held)


def test_the_image_is_named_where_the_names_are_upper_cased(
    runner: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows' environment holds IMAGEOS, and the key names the image (#3303)."""
    argv = ["tool", "mise-v2", str(canon(tmp_path / "canon"))]
    with monkeypatch.context() as windows:
        windows.setattr(os, "environ", WindowsEnviron(os.environ))
        assert gate_cache_key.main(argv, now=WHEN) == 0
    assert outputs(runner.read_text())["prefix"] == "mise-v2-linux-x64-ubuntu26-"


def test_a_missing_tree_is_red(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A canon tree without its files is a red step, not a key."""
    monkeypatch.setenv("MISE_TASK_NAME", "")
    monkeypatch.setenv("ORG_FINDINGS", "")
    monkeypatch.setattr(sys, "argv", ["gate_cache_key.py"])
    status = launcher.ended(
        lambda: gate_cache_key.main(["tool", "mise-v2", "/nonexistent"])
    )
    _out, err = capfd.readouterr()
    assert status == 1
    assert "gate_cache_key.py:" in err


def test_the_real_belt_lockfile_is_read(runner: Path) -> None:
    """The belt's own mise/mise.lock is what the key digests."""
    tree = ROOT
    status = launcher.ended(
        lambda: gate_cache_key.main(["tool", "mise-v2", str(tree)], now=WHEN)
    )
    got = outputs(runner.read_text())
    lock = (tree / "mise" / "mise.lock").read_bytes()
    assert status == 0
    assert got["key"].endswith("-b" + hashlib.sha256(lock).hexdigest())


def test_a_tree_without_a_belt_lockfile_is_red(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """No lockfile, no key: a key that cannot name the belt is refused."""
    tree = canon(tmp_path)
    (tree / "mise" / "mise.lock").unlink()
    status = launcher.ended(lambda: gate_cache_key.main(["tool", "mise-v2", str(tree)]))
    _out, err = capfd.readouterr()
    assert status == 1
    assert "mise.lock" in err


def test_a_workflow_not_utf8_is_red_by_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A ci.yml that is not UTF-8 is refused naming the file, not a key."""
    monkeypatch.setenv("MISE_TASK_NAME", "")
    monkeypatch.setenv("ORG_FINDINGS", "")
    monkeypatch.setattr(sys, "argv", ["gate_cache_key.py"])
    tree = canon(tmp_path)
    ci = tree / ".github" / "workflows" / "ci.yml"
    ci.write_bytes(b"version: \xff\n")
    status = launcher.ended(lambda: gate_cache_key.main(["tool", "mise-v2", str(tree)]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == f"gate_cache_key.py: {ci}: not UTF-8: byte 9 cannot be decoded\n"


# The key moves with the belt's tools and not with its tasks (#1414).
def test_a_belt_tool_bump_names_a_new_cache(runner: Path, tmp_path: Path) -> None:
    """Two lockfiles differing in one tool's version give two keys."""
    first = launcher.ended(
        lambda: gate_cache_key.main(
            ["tool", "mise-v2", str(canon(tmp_path / "a", ruff="0.17.4"))], now=WHEN
        )
    )
    old = outputs(runner.read_text())
    second = launcher.ended(
        lambda: gate_cache_key.main(
            ["tool", "mise-v2", str(canon(tmp_path / "b", ruff="0.17.5"))], now=WHEN
        )
    )
    new = outputs(runner.read_text())
    assert (first, second) == (0, 0)
    assert old["key"] != new["key"]
    assert old["prefix"] == new["prefix"]


def test_a_task_body_change_keeps_the_cache(runner: Path, tmp_path: Path) -> None:
    """Two config.tomls differing only in a task body give one key."""
    first = launcher.ended(
        lambda: gate_cache_key.main(
            ["tool", "mise-v2", str(canon(tmp_path / "a", body="ruff check"))], now=WHEN
        )
    )
    old = outputs(runner.read_text())
    second = launcher.ended(
        lambda: gate_cache_key.main(
            [
                "tool",
                "mise-v2",
                str(canon(tmp_path / "b", body="ruff check --preview")),
            ],
            now=WHEN,
        )
    )
    new = outputs(runner.read_text())
    assert (first, second) == (0, 0)
    assert old["key"] == new["key"]


CARGO_MUTANTS = "cargo:cargo-mutants"
GOMU = "go:github.com/sivchari/gomu/cmd/gomu"


class Caller:
    """The tool key, over a caller's repository of the row's files."""

    def __init__(self, runner: Path, tmp_path: Path, env: support.Env) -> None:
        """Take the runner's outputs, and one canon tree for every key."""
        self.out = runner
        self.tmp = tmp_path
        self.env = env
        self.canon = canon(tmp_path / "canon")
        self.trees = 0

    def key(
        self, monkeypatch: pytest.MonkeyPatch, files: dict[str, str], *argv: str
    ) -> dict[str, str]:
        """Name the cache from a new repository that tracks `files`.

        Returns:
            The step's outputs.

        """
        self.trees += 1
        tree = git_tree(self.tmp / f"tree{self.trees}", files, self.env())
        monkeypatch.chdir(tree)
        args = ["tool", "mise-v3", str(self.canon), *argv]
        assert gate_cache_key.main(args, now=WHEN) == 0
        return outputs(self.out.read_text())


@pytest.fixture
def caller(runner: Path, tmp_path: Path, env: support.Env) -> Caller:
    """Give each row its own Caller.

    Returns:
        The row's Caller.

    """
    return Caller(runner, tmp_path, env)


# The tool key names what the repository decides of the cache (#3158).
def test_two_trees_alike_name_one_cache(
    caller: Caller, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file no tool reads moves nothing."""
    first = caller.key(monkeypatch, CALLER)
    assert first == caller.key(monkeypatch, {**CALLER, "README.md": "others\n"})


@pytest.mark.parametrize(
    "files",
    [
        {**CALLER, "mise.toml": '[tools]\ngo = "1.28.0"\n'},
        {**CALLER, "mise.lock": "[[tools.go]]\n"},
        {**CALLER, ".config/mise/conf.d/more.toml": "[tools]\n"},
        {**CALLER, ".tool-versions": "go 1.27.5\n"},
    ],
    ids=["a pin", "a lock", "a fragment", "asdf's file"],
)
def test_a_mise_config_change_names_a_new_cache(
    files: dict[str, str], caller: Caller, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A changed or added config moves the key, and keeps the fallback."""
    before = caller.key(monkeypatch, CALLER)
    after = caller.key(monkeypatch, files)
    assert before["key"] != after["key"]
    assert before["prefix"] == after["prefix"]


def test_an_untracked_mise_config_names_nothing(
    caller: Caller, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The clone's belt is no part of the repository's configs (#1986)."""
    before = caller.key(monkeypatch, CALLER)
    (Path.cwd() / "mise.lock").write_text("[[tools.go]]\n")
    args = ["tool", "mise-v3", str(caller.canon)]
    assert gate_cache_key.main(args, now=WHEN) == 0
    assert outputs(caller.out.read_text()) == before


@pytest.mark.parametrize(
    ("adopting", "tools"),
    [
        ([".cargo/mutants.toml"], [CARGO_MUTANTS]),
        ([".gomuignore"], [GOMU]),
        ([".gomuignore", ".cargo/mutants.toml"], [CARGO_MUTANTS, GOMU]),
    ],
    ids=["rust", "go", "both"],
)
def test_adopting_a_mutation_names_a_new_cache(
    adopting: list[str],
    tools: list[str],
    caller: Caller,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The key ends in the lazy tools the tree adopts, and lists them."""
    before = caller.key(monkeypatch, CALLER)
    after = caller.key(monkeypatch, CALLER | dict.fromkeys(adopting, ""))
    assert not before["mutation-tools"]
    assert after["mutation-tools"] == " ".join(tools)
    assert after["key"] == "-".join([before["key"], *tools])


def test_a_job_that_installs_a_list_holds_no_mutation_tool(
    caller: Caller, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pgrx leg's cache is what its list names, adopted or not."""
    argv = ("--install", "jq")
    before = caller.key(monkeypatch, CALLER, *argv)
    adopted = {**CALLER, ".cargo/mutants.toml": ""}
    assert before == caller.key(monkeypatch, adopted, *argv)


LEG = "jq rust@1.97.1 cargo:cargo-pgrx@0.19.3 aqua:theseus-rs/postgresql-binaries@"


def leg(major: int, install: str) -> dict[str, str]:
    """Name a pgrx leg's cache, at the logged run's inputs (#1408).

    Returns:
        The names the workflow reads.

    """
    return gate_cache_key.names(f"mise-pgrx-v1-pg{major}", RUNNER, facts(), install)


# A job that installs a list keys its cache by the list (#1408).
def test_two_legs_have_two_prefixes() -> None:
    """By name: a pg14 leg never falls back to a pg18 leg's cache."""
    pg14, pg18 = leg(14, LEG + "14.24.1"), leg(18, LEG + "18.6.1")
    assert pg14["prefix"] == "mise-pgrx-v1-pg14-linux-x64-ubuntu26-"
    assert pg18["prefix"] == "mise-pgrx-v1-pg18-linux-x64-ubuntu26-"
    assert not pg18["key"].startswith(pg14["prefix"])
    assert not pg14["key"].startswith(pg18["prefix"])


def test_a_pin_bump_keeps_the_prefix_and_moves_the_key() -> None:
    """One leg, two lists: same fallback, different caches."""
    before = leg(18, LEG + "18.6.1")
    after = leg(18, LEG.replace("1.97.1", "1.98.0") + "18.6.1")
    assert before["prefix"] == after["prefix"]
    assert before["key"] != after["key"]
    assert after["key"].startswith(before["prefix"])


def test_the_digest_sits_before_the_belt() -> None:
    """The list's digest is in the key, after the config hash."""
    digest = gate_cache_key.install_digest(LEG + "18.6.1")
    assert leg(18, LEG + "18.6.1")["key"].endswith(
        f"-2026.11.6-p692-{HASH}-i{digest}-b{BELT}"
    )


def test_the_digest_is_mise_actions() -> None:
    """Order and flags do not change it: sorted tools, flags dropped."""
    assert gate_cache_key.install_digest("b a") == gate_cache_key.install_digest(
        "--locked a  b"
    )
    assert (
        gate_cache_key.install_digest("a b")
        == "c8687a08aa5d6ed2044328fa6a697ab8e96dc34291e8c2034ae8c38e6fcc6d65"
    )


@pytest.mark.parametrize("install", ["", "  ", "--locked"])
def test_no_list_is_todays_key(install: str) -> None:
    """The gate passes no list, and its key carries no digest of one."""
    out = gate_cache_key.names("mise-v2", RUNNER, facts(), install)
    assert f"{LOGGED}-b{BELT}" == out["key"]
    assert out["prefix"] == "mise-v2-linux-x64-ubuntu26-"


def test_main_reads_the_list(runner: Path, tmp_path: Path) -> None:
    """`--install` reaches the key the workflow reads."""
    tree = canon(tmp_path / "canon")
    argv = ["tool", "mise-pgrx-v1-pg18", str(tree), "--install", "jq rust@1"]
    status = launcher.ended(lambda: gate_cache_key.main(argv, now=WHEN))
    written = runner.read_text()
    digest = gate_cache_key.install_digest("jq rust@1")
    assert status == 0
    assert f"-i{digest}-b" in written
    assert "prefix=mise-pgrx-v1-pg18-linux-x64-ubuntu26-\n" in written


def test_the_tool_cache_says_its_names(
    runner: Path, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """One line on stdout: the key, its fallback and the path.

    No `now`: the period is the clock's, read around the call.
    """
    tree = canon(tmp_path / "canon")
    before = int(time.time()) // gate_cache_key.PERIOD_SECONDS
    status = launcher.ended(lambda: gate_cache_key.main(["tool", "mise-v2", str(tree)]))
    after = int(time.time()) // gate_cache_key.PERIOD_SECONDS
    got = outputs(runner.read_text())
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert any(f"-p{period}-" in got["key"] for period in {before, after})
    assert out == (
        f"gate-cache-key: {got['key']} (fallback mise-v2-linux-x64-ubuntu26-,"
        f" path {DATA})\n"
    )


def test_a_tool_cache_that_cannot_be_named_is_one_finding(
    runner: Path,
    tmp_path: Path,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No mise pin in ci.yml: the reason, under the step's task, nothing else."""
    as_task("gate")
    tree = canon(tmp_path / "canon")
    (tree / ".github" / "workflows" / "ci.yml").write_text("jobs: {}\n")
    status = launcher.ended(lambda: gate_cache_key.main(["tool", "mise-v2", str(tree)]))
    out, err = capfd.readouterr()
    assert (status, out, runner.read_text()) == (1, "", "")
    assert err == (
        "gate: expected one mise version pinned in the workflow, found none\n"
    )


def test_a_cache_must_be_named(capfd: pytest.CaptureFixture[str]) -> None:
    """No cache: argparse's exit 2, before anything is read."""
    with pytest.raises(SystemExit) as ended:
        gate_cache_key.main([])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines()[-1] == (
        "belt gate-cache-key: error: the following arguments are required: cache"
    )


# `rustc -vV` as Rust 1.97.1 prints it on the gate's runner. The rows
# below vary one line of it at a time.
RUSTC = """rustc 1.97.1 (6b00bc388 2026-08-05)
binary: rustc
commit-hash: 6b00bc3880198600130e1cf62b8f8a93494488cc
commit-date: 2026-08-05
host: x86_64-unknown-linux-gnu
release: 1.97.1
LLVM version: 21.1.2
"""


def asked(args: str, script: str) -> str:
    """Make a stub's script answer only the arguments the belt asks.

    Returns:
        `script`, behind a first line that exits 9 on any other words.

    """
    return f'[ "$*" = "{args}" ] || exit 9\n{script}'


def rustc_on_path(store: standins.Store, tmp: Path, script: str) -> str:
    """Plant a `rustc` that runs `script` on `-vV`, alone in a directory.

    Returns:
        A PATH holding only that directory.

    """
    bin_dir = tmp / "bin"
    store.plant(bin_dir / "rustc", f"#!/bin/sh\n{asked('-vV', script)}\n")
    return support.git_only(bin_dir)


CANON_REF = "v1.76.0"
# A Rust tree as edtf's was before pg19: one crate, one major.
TREE = {
    "Cargo.toml": '[package]\nname = "edtf"\n\n[features]\npg18 = []\n',
    "Cargo.lock": "version = 4\n",
    "mise.toml": '[tools]\nrust = "1.97.1"\n',
}

CARGO = ["cargo", "--canon-ref", CANON_REF]


def git_tree(root: Path, files: dict[str, str], environ: dict[str, str]) -> Path:
    """Write `files` into a fresh repository at `root` and track them.

    Returns:
        `root`.

    """
    subprocess.run(["git", "init", "-q", str(root)], env=environ, check=True)
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    subprocess.run(
        ["git", "-C", str(root), "add", "--", *files], env=environ, check=True
    )
    return root


class Cargo:
    """The gate's runner as the cargo caches' step meets it (#1864, #2045)."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        *,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Put a `rustc` on PATH and set the step's environment, nothing else."""
        self.tmp = tmp_path
        self.store = store
        self.git_env = env()
        self.path = rustc_on_path(store, tmp_path, f"printf '%s' '{RUSTC}'")
        self.out = tmp_path / "out"
        self.out.touch()
        self.trees = 0
        step = {
            **RUNNER,
            "ImageVersion": "20261116.1.0",
            "GITHUB_OUTPUT": str(self.out),
            "PATH": self.path,
        }
        for name in list(os.environ):
            monkeypatch.delenv(name)
        for name, value in step.items():
            monkeypatch.setenv(name, value)

    def tree(
        self, files: dict[str, str] = TREE, untracked: dict[str, str] | None = None
    ) -> Path:
        """Track `files` in a repository of their own, `untracked` beside them.

        Returns:
            The tree's root.

        """
        self.trees += 1
        tree = git_tree(self.tmp / f"tree{self.trees}", files, self.git_env)
        for name, text in (untracked or {}).items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(text)
        return tree

    def stub(self, name: str, script: str) -> Path:
        """Plant a command `name` on the step's PATH that runs `script`.

        Returns:
            Its path.

        """
        return self.store.plant(Path(self.path) / name, f"#!/bin/sh\n{script}\n")

    def written(self) -> dict[str, str]:
        """Read the step's outputs so far.

        Returns:
            Each name's last value.

        """
        return outputs(self.out.read_text())


@pytest.fixture
def cargo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    store: standins.Store,
) -> Cargo:
    """Give each row the cargo step's runner.

    Returns:
        The runner.

    """
    return Cargo(tmp_path, monkeypatch, env=env, store=store)


def test_the_same_compiler_gives_the_same_digest() -> None:
    """One `rustc -vV`, one digest: a rerun hits."""
    assert gate_cache_key.rustc_digest(RUSTC) == gate_cache_key.rustc_digest(RUSTC)


def test_each_line_moves_the_digest() -> None:
    """A change to any one line of `rustc -vV` names a new cache."""
    rows = [
        ("release", "release: 1.97.1", "release: 1.100.0"),
        ("LLVM", "LLVM version: 21.1.2", "LLVM version: 22.1.0"),
        ("commit", "6b00bc3880198600130e1cf62b8f8a93494488cc", "0" * 40),
        ("host", "x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu"),
    ]
    before = gate_cache_key.rustc_digest(RUSTC)
    for _label, old, new in rows:
        assert old in RUSTC
        after = gate_cache_key.rustc_digest(RUSTC.replace(old, new))
        assert before != after


@pytest.mark.parametrize("text", ["", "binary: rustc\n"])
def test_text_naming_no_compiler_is_red(text: str) -> None:
    """Empty output is refused, never digested into a key."""
    with pytest.raises(findings.RefusedError, match="printed no release line"):
        gate_cache_key.rustc_digest(text)


def test_main_writes_the_digest_of_the_rustc_on_path(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`cargo` asks PATH's rustc, writes `digest` for the key and says so."""
    monkeypatch.chdir(cargo.tree())
    status = launcher.ended(lambda: gate_cache_key.main(CARGO))
    got = cargo.written()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert gate_cache_key.rustc_digest(RUSTC) == got["digest"]
    assert {"digest", "inputs"} == set(got)
    assert out == (
        f"gate-cache-key: {got['digest']} for rustc 1.97.1 (6b00bc388 2026-08-05),"
        f" inputs {got['inputs']}\n"
    )


def test_two_releases_on_path_give_two_keys(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two toolchains differing only in release write two digests."""
    bumped = RUSTC.replace("release: 1.97.1", "release: 1.100.0")
    monkeypatch.chdir(cargo.tree())
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    old = cargo.written()["digest"]
    cargo.stub("rustc", f"printf '%s' '{bumped}'")
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    new = cargo.written()["digest"]
    assert (first, second) == (0, 0)
    assert old != new


def test_no_rustc_is_red(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A job with a cargo cache and no compiler fails by name."""
    monkeypatch.chdir(cargo.tree())
    monkeypatch.setenv("PATH", str(cargo.tmp / "tree1"))
    status = launcher.ended(lambda: gate_cache_key.main(CARGO))
    _out, err = capfd.readouterr()
    assert status == 1
    assert not cargo.out.read_text()
    assert "no rustc on PATH" in err


def test_a_failing_rustc_is_red(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A rustup proxy with no toolchain installed fails by its message."""
    cargo.stub("rustc", "echo 'toolchain 1.100.0 is not installed' >&2; exit 1")
    monkeypatch.chdir(cargo.tree())
    status = launcher.ended(lambda: gate_cache_key.main(CARGO))
    _out, err = capfd.readouterr()
    assert status == 1
    assert not cargo.out.read_text()
    assert "-vV exited 1: toolchain 1.100.0 is not installed" in err


def test_a_rustc_that_cannot_start_is_refused(cargo: Cargo) -> None:
    """A rustc on PATH that is no program: the system's reason, for any caller."""
    cargo.store.plant(Path(cargo.path) / "rustc", "no program\n")
    with pytest.raises(findings.RefusedError) as refused:
        gate_cache_key.rustc_verbose()
    assert str(refused.value) == "[Errno 8] Exec format error: 'rustc'"


def test_a_tracked_input_gone_from_the_disk_is_refused(
    cargo: Cargo,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An input the key cannot digest is named, and no key is written."""
    as_task("gate")
    tree = cargo.tree()
    (tree / "Cargo.lock").unlink()
    monkeypatch.chdir(tree)
    status = launcher.ended(lambda: gate_cache_key.main(CARGO))
    out, err = capfd.readouterr()
    assert (status, out, cargo.out.read_text()) == (1, "", "")
    gone = Path.cwd() / "Cargo.lock"
    assert err == f"gate: [Errno 2] No such file or directory: '{gone}'\n"


def test_rustc_runs_under_the_environment_it_is_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """A RUSTUP_TOOLCHAIN the caller names reaches the rustup proxy."""
    path = rustc_on_path(store, tmp_path, 'echo "release: ${RUSTUP_TOOLCHAIN:-none}"')
    monkeypatch.setenv("PATH", path)
    monkeypatch.delenv("RUSTUP_TOOLCHAIN", raising=False)
    asked_for = {"PATH": path, "RUSTUP_TOOLCHAIN": "nightly-2026-07-20"}
    assert gate_cache_key.rustc_verbose(asked_for) == "release: nightly-2026-07-20\n"
    assert gate_cache_key.rustc_verbose() == "release: none\n"


# The cargo key names every declared input of its builds (#2045).
def assert_moves_inputs_only(before: dict[str, str], after: dict[str, str]) -> None:
    """Hold the compiler's digest and move `inputs`."""
    assert before["digest"] == after["digest"]
    assert before["inputs"] != after["inputs"]


def test_a_feature_change_moves_inputs(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Edtf's pg19: one manifest's features, the measured case."""
    pg19 = TREE["Cargo.toml"] + "pg19 = []\n"
    monkeypatch.chdir(cargo.tree())
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = cargo.written()
    monkeypatch.chdir(cargo.tree({**TREE, "Cargo.toml": pg19}))
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second) == (0, 0)
    assert_moves_inputs_only(before, cargo.written())


def test_a_member_manifest_change_moves_inputs(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A workspace member's manifest is named as the root's is."""
    member = {**TREE, "crates/pg/Cargo.toml": '[package]\nname = "pg"\n'}
    bumped = {**member, "crates/pg/Cargo.toml": '[package]\nname = "pg2"\n'}
    monkeypatch.chdir(cargo.tree(member))
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = cargo.written()
    monkeypatch.chdir(cargo.tree(bumped))
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second) == (0, 0)
    assert_moves_inputs_only(before, cargo.written())


def test_a_mise_config_change_moves_inputs(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tool pin (the Postgres pgrx records the path of) is an input."""
    pinned = {**TREE, "mise.toml": TREE["mise.toml"] + 'postgres = "18.1"\n'}
    monkeypatch.chdir(cargo.tree())
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = cargo.written()
    monkeypatch.chdir(cargo.tree(pinned))
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second) == (0, 0)
    assert_moves_inputs_only(before, cargo.written())


def test_a_canon_change_moves_inputs(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The belt's flags and variables reach cargo: its ref is an input."""
    monkeypatch.chdir(cargo.tree())
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = cargo.written()
    second = launcher.ended(
        lambda: gate_cache_key.main(["cargo", "--canon-ref", "v1.77.0"])
    )
    assert (first, second) == (0, 0)
    assert_moves_inputs_only(before, cargo.written())


def test_an_image_build_number_holds_inputs(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two fleets, one toolchain: the build number names nothing (#2066)."""
    monkeypatch.chdir(cargo.tree())
    monkeypatch.setenv("ImageVersion", "20261116.88.1")
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = cargo.written()
    monkeypatch.setenv("ImageVersion", "20261116.202.1")
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second) == (0, 0)
    assert before == cargo.written()


def test_identical_trees_give_the_same_inputs(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two runs over the same tree hit the same entry."""
    monkeypatch.chdir(cargo.tree())
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = cargo.written()
    monkeypatch.chdir(cargo.tree())
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second) == (0, 0)
    assert before == cargo.written()


def test_an_untracked_manifest_changes_nothing(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file CI never checks out builds nothing and names nothing."""
    stray = {"Cargo.toml": "[workspace]\n", "scratch/Cargo.toml": "x\n"}
    tracked = {k: v for k, v in TREE.items() if k != "Cargo.toml"}
    monkeypatch.chdir(cargo.tree(tracked))
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = cargo.written()
    monkeypatch.chdir(cargo.tree(tracked, untracked=stray))
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second) == (0, 0)
    assert before == cargo.written()


@pytest.mark.parametrize(
    "argv", [["cargo", "--canon-ref", ""], ["cargo"]], ids=["empty", "unset"]
)
def test_no_canon_ref_is_red(
    argv: list[str],
    cargo: Cargo,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An empty or absent ref is refused, never hashed into a key."""
    as_task("gate")
    monkeypatch.chdir(cargo.tree())
    status = launcher.ended(lambda: gate_cache_key.main(argv))
    out, err = capfd.readouterr()
    assert (status, out, cargo.out.read_text()) == (1, "", "")
    assert err == (
        "gate: no --canon-ref: the cargo key would omit the belt that drives cargo\n"
    )


def test_no_output_file_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The step's outputs have nowhere to go: refused by name."""
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    with pytest.raises(findings.RefusedError, match=r"^GITHUB_OUTPUT must be set$"):
        gate_cache_key.write_outputs({"key": "k"})


def test_the_inputs_are_their_documented_digest(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The image, the toolchain, the ref, then each tracked input in order.

    Run from outside the tree: the root is the argument, not the working
    directory. No compiler and no `ldd` on PATH: each entry is absent.
    """
    tree = cargo.tree()
    monkeypatch.chdir(tmp_path)
    tools = "".join(f"{name}\0absent\n" for name in ("cc", "c++", "clang", "libc"))
    want = hashlib.sha256(f"ubuntu26\0{tools}{CANON_REF}\n".encode())
    for name in sorted(TREE):
        content = hashlib.sha256(TREE[name].encode()).hexdigest()
        want.update(f"{name}\0{content}\n".encode())
    got = gate_cache_key.cargo_inputs(tree, {"ImageOS": "ubuntu26"}, CANON_REF)
    assert got == want.hexdigest()


# `--version` as the gate's runner prints it, first line (#2066).
CC = "x86_64-linux-gnu-gcc-15 (Ubuntu 15.2.0-16ubuntu1) 15.2.0"
CLANG = "Ubuntu clang version 21.1.8 (6ubuntu1)"
LDD = "ldd (Ubuntu GLIBC 2.43-2ubuntu2.7) 2.43"
NEWER = "echo 'a newer build'"


@pytest.fixture
def toolchain(cargo: Cargo, monkeypatch: pytest.MonkeyPatch) -> Cargo:
    """Put the image's toolchain and an `xcrun` on PATH, in a tracked tree.

    The `xcrun` finds the row's `clang` on PATH, so the rows read the
    same stub on Darwin as `clang` on PATH does elsewhere.

    Returns:
        The cargo step's runner, standing in the tree.

    """
    cargo.stub("xcrun", asked("--find clang", "command -v clang || exit 1"))
    for name, text in (("cc", CC), ("c++", CC), ("clang", CLANG), ("ldd", LDD)):
        cargo.stub(name, asked("--version", f"echo '{text}'"))
    monkeypatch.chdir(cargo.tree())
    return cargo


def test_a_cc_change_moves_inputs(toolchain: Cargo) -> None:
    """`cc` on PATH is the C compiler cargo's build scripts run."""
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = toolchain.written()
    toolchain.stub("cc", NEWER)
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second) == (0, 0)
    assert_moves_inputs_only(before, toolchain.written())


def test_a_cxx_change_moves_inputs(toolchain: Cargo) -> None:
    """`c++` on PATH is the C++ compiler they run."""
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = toolchain.written()
    toolchain.stub("c++", NEWER)
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second) == (0, 0)
    assert_moves_inputs_only(before, toolchain.written())


def test_a_clang_change_moves_inputs(toolchain: Cargo) -> None:
    """The clang driver pgrx runs, and so its libclang, is an input."""
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = toolchain.written()
    toolchain.stub("clang", NEWER)
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second) == (0, 0)
    assert_moves_inputs_only(before, toolchain.written())


@pytest.mark.parametrize(
    ("variable", "named", "default"),
    [("CC", "gcc-15", "cc"), ("CXX", "g++-15", "c++")],
)
def test_inputs_follow_the_named_compiler(
    toolchain: Cargo,
    monkeypatch: pytest.MonkeyPatch,
    variable: str,
    named: str,
    default: str,
) -> None:
    """`$CC` and `$CXX` name the compiler, so the one on PATH is not read."""
    toolchain.stub(named, f"echo '{CC}'")
    monkeypatch.setenv(variable, named)
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = toolchain.written()
    toolchain.stub(named, NEWER)
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    moved = toolchain.written()
    toolchain.stub(default, NEWER)
    third = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second, third) == (0, 0, 0)
    assert_moves_inputs_only(before, moved)
    assert moved == toolchain.written()


def test_inputs_follow_clang_path(
    toolchain: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`$CLANG_PATH` is the driver pgrx runs, as pgrx_env.py names it."""
    monkeypatch.setenv("CLANG_PATH", str(toolchain.stub("clang-21", f"echo '{CLANG}'")))
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = toolchain.written()
    toolchain.stub("clang-21", NEWER)
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    moved = toolchain.written()
    toolchain.stub("clang", NEWER)
    third = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second, third) == (0, 0, 0)
    assert_moves_inputs_only(before, moved)
    assert moved == toolchain.written()


def test_a_libc_change_moves_inputs(toolchain: Cargo) -> None:
    """The first line of `ldd --version` carries the package revision."""
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = toolchain.written()
    toolchain.stub("ldd", "echo 'ldd (Ubuntu GLIBC 2.43-2ubuntu2.8) 2.43'")
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second) == (0, 0)
    assert_moves_inputs_only(before, toolchain.written())


def test_no_toolchain_is_absent_not_red(toolchain: Cargo) -> None:
    """A runner without them builds nothing that needs them."""
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    present = toolchain.written()
    for name in ("cc", "c++", "clang", "ldd", "xcrun"):
        (Path(toolchain.path) / name).unlink()
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second) == (0, 0)
    assert present["inputs"] != toolchain.written()["inputs"]


def test_a_failing_ldd_is_absent(toolchain: Cargo) -> None:
    """An `ldd` that cannot report a glibc (musl) is not a finding."""
    toolchain.stub("ldd", "exit 1")
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    failing = toolchain.written()
    (Path(toolchain.path) / "ldd").unlink()
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
    assert (first, second) == (0, 0)
    assert failing == toolchain.written()


def test_a_clang_that_cannot_report_is_red(
    toolchain: Cargo, capfd: pytest.CaptureFixture[str]
) -> None:
    """The key never names a compiler it could not identify."""
    toolchain.stub("clang", "echo broken >&2; exit 3")
    status = launcher.ended(lambda: gate_cache_key.main(CARGO))
    _out, err = capfd.readouterr()
    assert status == 1
    assert not toolchain.out.read_text()
    assert "clang --version exited 3" in err


# Each toolchain entry, read where the step reads it (#2066).
def test_a_compiler_is_its_real_path_and_its_version(toolchain: Cargo) -> None:
    """A `cc` that is a link names the file it resolves to, then `--version`."""
    gcc = toolchain.stub("gcc-15", asked("--version", f"echo '{CC}'"))
    link = Path(toolchain.path) / "cc"
    link.unlink()
    link.symlink_to(gcc)
    real = os.path.realpath(gcc)
    assert gate_cache_key.compiler_identity("cc") == f"{real}\n{CC}\n"


@pytest.mark.usefixtures("toolchain")
def test_a_compiler_not_found_is_absent() -> None:
    """A name PATH does not resolve is absent, never run."""
    assert gate_cache_key.compiler_identity("gcc-99") == gate_cache_key.ABSENT


def test_the_toolchain_is_each_entry_in_order(toolchain: Cargo) -> None:
    """`cc`, `c++`, `clang`, `libc`: a name, a NUL, its identity, a newline."""
    bin_dir = os.path.realpath(toolchain.path)
    want = (
        f"cc\0{bin_dir}/cc\n{CC}\n\n"
        f"c++\0{bin_dir}/c++\n{CC}\n\n"
        f"clang\0{bin_dir}/clang\n{CLANG}\n\n"
        f"libc\0{LDD}\n"
    )
    assert gate_cache_key.toolchain({}) == want


def test_the_c_library_is_the_first_line(toolchain: Cargo) -> None:
    """`ldd --version` prints its copyright after: only the first line names it."""
    toolchain.stub("ldd", asked("--version", f"echo '{LDD}'; echo 'Copyright'"))
    assert gate_cache_key.libc_identity() == LDD


def test_an_ldd_that_says_nothing_is_absent(toolchain: Cargo) -> None:
    """Exit 0 and no output names no C library."""
    toolchain.stub("ldd", asked("--version", "exit 0"))
    assert gate_cache_key.libc_identity() == gate_cache_key.ABSENT


def system_is(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """Make `platform.system()` answer `name`."""

    def system() -> str:
        return name

    monkeypatch.setattr(platform, "system", system)


def test_off_darwin_clang_is_the_one_on_path(
    toolchain: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Linux: PATH's `clang`, never what `xcrun` would find."""
    system_is(monkeypatch, "Linux")
    toolchain.stub("xcrun", asked("--find clang", "echo /xcode/clang"))
    assert gate_cache_key.clang_driver({}) == str(Path(toolchain.path) / "clang")


@pytest.mark.parametrize(
    ("script", "want"),
    [
        ("echo /xcode/clang", "/xcode/clang"),
        ("echo /xcode/clang; exit 1", None),
        ("echo ' '", None),
    ],
    ids=["found", "failing", "blank"],
)
def test_on_darwin_clang_is_the_one_xcrun_finds(
    toolchain: Cargo, monkeypatch: pytest.MonkeyPatch, script: str, want: str | None
) -> None:
    """Darwin: what `xcrun --find clang` prints, where it succeeds with a path."""
    system_is(monkeypatch, "Darwin")
    toolchain.stub("xcrun", asked("--find clang", script))
    assert gate_cache_key.clang_driver({}) == want


def test_on_darwin_without_xcrun_there_is_no_clang(
    toolchain: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No `xcrun`: no driver, though a `clang` is on PATH."""
    system_is(monkeypatch, "Darwin")
    (Path(toolchain.path) / "xcrun").unlink()
    assert gate_cache_key.clang_driver({}) is None


# Every coverage directory names its compiler (#1877).
@pytest.fixture
def coverage_step(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run as a coverage script runs `digest`: its task, no other variable."""
    for name in list(os.environ):
        monkeypatch.delenv(name)
    monkeypatch.setenv("MISE_TASK_NAME", "coverage:check")


@pytest.mark.usefixtures("coverage_step")
def test_the_same_rustc_gives_the_same_sixteen_hex(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> None:
    """One `rustc -vV`, one directory: the cache key's digest, cut to 16."""
    monkeypatch.setenv("PATH", rustc_on_path(store, tmp_path, f"printf '%s' '{RUSTC}'"))
    first = launcher.ended(lambda: gate_cache_key.main(["digest"]))
    once = capfd.readouterr()
    second = launcher.ended(lambda: gate_cache_key.main(["digest"]))
    again = capfd.readouterr()
    whole = hashlib.sha256(RUSTC.encode()).hexdigest()
    assert (first, second) == (0, 0)
    assert (once.out, once.err) == (f"{whole[:16]}\n", "")
    assert once == again


@pytest.mark.usefixtures("coverage_step")
def test_a_different_release_gives_a_different_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> None:
    """1.97.1 and 1.100.0 differ only in `release:`: two directories."""
    bumped = RUSTC.replace("release: 1.97.1", "release: 1.100.0")
    monkeypatch.setenv("PATH", rustc_on_path(store, tmp_path, f"printf '%s' '{RUSTC}'"))
    first = launcher.ended(lambda: gate_cache_key.main(["digest"]))
    old = capfd.readouterr().out
    monkeypatch.setenv(
        "PATH", rustc_on_path(store, tmp_path / "b", f"printf '%s' '{bumped}'")
    )
    second = launcher.ended(lambda: gate_cache_key.main(["digest"]))
    new = capfd.readouterr().out
    assert (first, second) == (0, 0)
    assert re.search(r"^[0-9a-f]{16}\n$", new)
    assert old != new


@pytest.mark.usefixtures("coverage_step")
def test_directory_no_rustc_is_red(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No compiler: red by name, and no directory printed."""
    monkeypatch.setenv("PATH", str(tmp_path))
    status = launcher.ended(lambda: gate_cache_key.main(["digest"]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == (
        "coverage:check: no rustc on PATH: a cargo cache or a measurement"
        " directory must name the compiler that fills it\n"
    )


@pytest.mark.usefixtures("coverage_step")
def test_directory_a_failing_rustc_is_red(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> None:
    """A rustup proxy with no toolchain: red by its message."""
    script = "echo 'toolchain nightly-2026-07-20 is not installed' >&2; exit 1"
    monkeypatch.setenv("PATH", rustc_on_path(store, tmp_path, script))
    status = launcher.ended(lambda: gate_cache_key.main(["digest"]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert "-vV exited 1: toolchain nightly-2026-07-20 is not installed" in err


@pytest.mark.usefixtures("coverage_step")
def test_no_release_line_is_red(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> None:
    """Output naming no compiler names no directory."""
    monkeypatch.setenv("PATH", rustc_on_path(store, tmp_path, "echo 'binary: rustc'"))
    status = launcher.ended(lambda: gate_cache_key.main(["digest"]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert "printed no release line" in err
