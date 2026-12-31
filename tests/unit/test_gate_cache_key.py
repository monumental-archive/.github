"""The gate's tool cache keeps mise-action's name (#1406, #1414).

The fixture is not written by hand: the key below is the one mise-action
v5.2.7 logged restoring the canon's own gate on main, run 44151533572 at
d46ae3b (2026-11-17), and the hash is that commit's belt config then its
mise.toml, digested as @actions/glob does — reproduced before this was
written. #3158 digests the mise configs in the belt, another digest over
the same files, the belt's tools locked among them (#3459). #3460 names
each row's cache for the row.
#1864 adds the cargo caches' compiler digest, read from `rustc -vV`;
#2045 the digest of every other input that decides what the cargo caches
hold; #3934 the digest of the workspace's own crates; #3310 the digest of
the lock mutmut is built from.
"""

import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, override

import pytest

from belt import findings, gate_cache_key, identity, launcher
from tests.support import shared as support
from tests.support import standins
from tests.support.workflow_command import read_back

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


LOGGED = (
    "mise-v2-linux-x64-ubuntu26-2026.11.6-p692-"
    "603294384eb88f9566d4631a33547c8f7b916d5edf000a69b2836d3af20d0ca8"
)
HASH = LOGGED.rsplit("-", 1)[1]
# 2026-11-17T18:47:13Z, when the run restored it.
WHEN = 1794941233.0
RUNNER = {"ImageOS": "ubuntu26", "HOME": "/home/runner"}
# Where mise keeps its data on the runner, and its answer saying so.
DATA = "/home/runner/.local/share/mise"
VERSION = "2026.11.6 linux-x64 (2026-11-14)"
DOCTOR = json.dumps({"version": VERSION, "dirs": {"data": DATA}, "errors": []})
PATHS = f"{DATA}/installs/cargo-*\n{DATA}/installs/go-*"


def facts(version: str = "2026.11.6", now: float = WHEN) -> gate_cache_key.Facts:
    """Give the logged run's facts, one of them moved.

    Returns:
        The facts.

    """
    return gate_cache_key.Facts(version, "linux-x64", now, HASH, Path(DATA))


# The key has the action's parts, in its order.
def test_the_logged_key() -> None:
    """Run 44151533572's inputs render the key it restored."""
    out = gate_cache_key.names(
        "mise-v2",
        RUNNER,
        facts(),
    )
    assert out["key"] == LOGGED


def test_the_path_is_mises_data_dir() -> None:
    """The path list is part of the cache version: mise's word, unchanged.

    Under it, what a compiler builds and no download (#3460).
    """
    out = gate_cache_key.names(
        "mise-v2",
        RUNNER,
        facts(),
    )
    assert out["paths"] == PATHS


# A mise asked about itself: each file beside it is a part of its answer,
# and `asked` a line for each start, whether it may make a request.
MISE = f"""#!{sys.executable}
import os, pathlib, sys
here = pathlib.Path(__file__).parent
with (here / "asked").open("a") as asked:
    asked.write(os.environ.get("MISE_OFFLINE", "online") + "\\n")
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
    """Stand in for mise in `directory`, asked about itself."""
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
    answer = json.dumps({"version": VERSION, "dirs": {"data": data}})
    doctor(store, tmp_path, answer, status=status)
    assert gate_cache_key.reported() == ("2026.11.6", Path(data))


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ("", "Expecting value: line 1 column 1 (char 0)"),
        ("[]", "the answer is not an object"),
        ("{}", "dirs is not an object"),
        ('{"dirs": {}}', "dirs.data is not a string"),
        (r'{"dirs": {"data": "a\u0000b"}}', "dirs.data is not a path"),
        ('{"dirs": {"data": "/d"}}', "version is not a string"),
        (
            '{"dirs": {"data": "/d"}, "version": "mise 2026.11.6 x"}',
            "version names no release: 'mise 2026.11.6 x'",
        ),
    ],
    ids=[
        "nothing",
        "a list",
        "no directories",
        "no data directory",
        "a data directory that is no path",
        "no version",
        "a version that is none",
    ],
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
        gate_cache_key.reported()
    assert str(caught.value) == (
        f"`mise doctor -J` did not name mise's version and data directory: {why}"
    )
    assert caught.value.detail == ("mise: a config is not trusted", "mise: exit")


def test_no_mise_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No mise on PATH: the system's words, under the question's name."""
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(findings.RefusedError, match=r".") as caught:
        gate_cache_key.reported()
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
    assert f"mise-v2-linux-x64-self-hosted-2026.11.6-p692-{HASH}" == out["key"]


def test_mise_env_joins_with_dashes() -> None:
    """MISE_ENV's commas become dashes, after the version."""
    env = {**RUNNER, "MISE_ENV": "ci,linux"}
    out = gate_cache_key.names("mise-v2", env, facts())
    assert "-2026.11.6-ci-linux-p692-" in out["key"]


# The target is read, never assumed.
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


def outputs(written: str) -> dict[str, str]:
    """Read what a step wrote to GITHUB_OUTPUT, the last of a name winning.

    Returns:
        Each output's value, by name.

    """
    return dict(read_back(written))


# The workflow reads three outputs.
def test_writes_the_outputs(runner: Path) -> None:
    """key, prefix and paths land in GITHUB_OUTPUT, and nothing else."""
    status = launcher.ended(lambda: gate_cache_key.main(["tool", "mise-v2"], now=WHEN))
    got = outputs(runner.read_text())
    assert status == 0
    assert got["key"] == f"{LOGGED.removesuffix(HASH)}{CALLER_CONFIG}"
    assert set(got) == {"key", "prefix", "paths"}
    assert got["prefix"] == "mise-v2-linux-x64-ubuntu26-"
    assert got["paths"] == PATHS


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Stand in mise's data directory.

    Returns:
        It, not yet made.

    """
    path = tmp_path / "data"

    def reported() -> gate_cache_key.Mise:
        return gate_cache_key.Mise("2026.11.6", path)

    monkeypatch.setattr(gate_cache_key, "reported", reported)
    return path


# A row that built nothing saves nothing (#3460).
SAID = {"true": "a tool to keep", "false": "nothing built, no entry"}


@pytest.mark.parametrize(
    ("installed", "said"),
    [
        (["cargo-cargo-pgrx", "jq"], "true"),
        (["go-github-com-sivchari-gomu-cmd-gomu"], "true"),
        (["conda-libvips"], "false"),
        (["jq", "python", "go", "rust"], "false"),
        ([], "false"),
    ],
    ids=["cargo's", "go's", "conda's", "downloads and the Go toolchain", "nothing"],
)
def test_a_row_says_whether_it_built_a_tool(
    installed: list[str],
    said: str,
    runner: Path,
    data: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Read from mise's own directory, by the backend a tool's is named for."""
    for tool in installed:
        (data / "installs" / tool).mkdir(parents=True)
    assert launcher.ended(lambda: gate_cache_key.main(["built"])) == 0
    assert outputs(runner.read_text()) == {"built": said}
    assert capfd.readouterr() == (f"gate-cache-key: {SAID[said]}\n", "")


# What the kept `mutants/` is named by (#3310).
def test_the_mutants_are_named_by_the_belts_lock(
    runner: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The belt's own, whatever repository the step stands in."""
    monkeypatch.setattr(gate_cache_key, "MISE", tmp_path / "belt")
    lock = tmp_path / "belt" / "pytest" / "uv.lock"
    lock.parent.mkdir(parents=True)
    lock.write_bytes(b"mutmut at a commit\n")
    digest = hashlib.sha256(b"mutmut at a commit\n").hexdigest()
    assert gate_cache_key.main(["mutmut"]) == 0
    assert outputs(runner.read_text()) == {"digest": digest}
    said = f"gate-cache-key: {digest} for the lock of mutmut\n"
    assert capfd.readouterr() == (said, "")


# Where mise keeps what a config includes, held before it is saved (#3594).
FETCHED = ("config-includes", "remote-git-tasks-cache")
KEEPS = {"true": "a copy to keep", "false": "nothing fetched, no entry"}


def cached_in(store: standins.Store, where: Path, said: str) -> None:
    """Stand in for a mise whose `cache path` runs the shell line `said`."""
    store.plant(
        where / "mise", f'#!/bin/sh\n[ "$*" = "cache path" ] || exit 9\n{said}\n'
    )


class Copy:
    """Mise's copy of the canon, held as the gate's step holds it (#3594)."""

    def __init__(self, cache: Path, out: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Take where mise caches, and the runner's outputs."""
        self.cache = cache
        self.out = out
        self.monkeypatch = monkeypatch

    def held(self, *directories: Path) -> int:
        """Run the command over the directories a step states, a line each.

        Returns:
            Its status.

        """
        self.monkeypatch.setenv("DIRECTORIES", "\n".join(map(str, directories)))
        return launcher.ended(lambda: gate_cache_key.main(["includes"]))


@pytest.fixture
def copy(
    runner: Path, tmp_path: Path, store: standins.Store, monkeypatch: pytest.MonkeyPatch
) -> Copy:
    """Stand in a mise that says where it caches, on the runner's PATH.

    Returns:
        The row's Copy, its directory not yet made.

    """
    path = tmp_path / "cache" / "mise"
    path.parent.mkdir()
    cached_in(store, tmp_path / "git", f"echo '{path}'")
    return Copy(path, runner, monkeypatch)


# How a config takes the belt's tools, and its tasks, from an address or a tree.
TOOLS = 'include = ["{}mise/include/base.toml{}"]\n'
TASKS = '[task_config]\nincludes = ["{}mise/tasks{}", "mise-tasks"]\n'


def by_address(config: str, repository: str) -> str:
    """Take what a config includes from a repository of github.com's.

    Returns:
        The config's text.

    """
    at = f"git::https://github.com/{repository}.git//"
    return config.format(at, f"?ref={'a' * 40}")


@pytest.mark.parametrize(
    "files",
    [
        {"mise.toml": TOOLS},
        {"mise.toml": TASKS},
        {"mise.rust.toml": TOOLS},
        {".config/mise/conf.d/belt.toml": TOOLS},
    ],
    ids=["tools", "tasks", "an environment's", "a config directory's"],
)
def test_a_copy_of_the_canon_is_kept_where_both_directories_are_there(
    files: dict[str, str],
    env: support.Env,
    copy: Copy,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Whichever config includes it; what is no config of mise's is not read."""
    canon = identity.repository()
    texts = {name: by_address(config, canon) for name, config in files.items()}
    git_tree(Path.cwd(), {**texts, ".tool-versions": "go 1.27.5\n"}, env())
    for fetched in FETCHED:
        (copy.cache / fetched).mkdir(parents=True)
    link = copy.cache.with_name("short")
    link.symlink_to(copy.cache)
    assert copy.held(link / FETCHED[0], copy.cache / FETCHED[1]) == 0
    assert outputs(copy.out.read_text()) == {"kept": "true"}
    assert capfd.readouterr() == (f"gate-cache-key: {KEEPS['true']}\n", "")


@pytest.mark.parametrize("there", [FETCHED[:1], FETCHED[1:], ()])
def test_a_directory_that_should_be_there_and_is_not_is_red(
    there: tuple[str, ...],
    copy: Copy,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each is named, and the action to mend, and nothing is written (#3820)."""
    as_task("gate")
    Path("mise.toml").write_text(by_address(TOOLS, identity.repository()))
    for name in there:
        (copy.cache / name).mkdir(parents=True)
    assert copy.held(*(copy.cache / name for name in FETCHED)) == 1
    gone = ", no ".join(f"{copy.cache}/{name}" for name in FETCHED if name not in there)
    out, err = capfd.readouterr()
    assert (out, copy.out.read_text()) == ("", "")
    assert err == (
        f"gate: a mise config includes the canon, and there is no {gone}\n"
        "  .github/actions/mise-includes names each directory mise keeps its copy in\n"
    )


@pytest.mark.parametrize(
    "config",
    [TOOLS.format("", ""), TASKS.format("", ""), by_address(TASKS, "octo/other")],
    ids=["tools by path", "tasks by path", "another repository's"],
)
def test_a_repository_that_takes_nothing_from_the_canon_keeps_no_copy(
    config: str, copy: Copy, capfd: pytest.CaptureFixture[str]
) -> None:
    """No directory is looked for: there is none, and it is not red (#3820)."""
    Path("mise.toml").write_text(config)
    assert copy.held(*(copy.cache / name for name in FETCHED)) == 0
    assert outputs(copy.out.read_text()) == {"kept": "false"}
    assert capfd.readouterr() == (f"gate-cache-key: {KEEPS['false']}\n", "")


def test_the_directories_are_read_from_the_environment(
    copy: Copy, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A line each, and none is an argument: Windows ends one at a line (#3859)."""
    paths = "\n".join(f"{copy.cache}/{name}" for name in FETCHED)
    monkeypatch.setenv("DIRECTORIES", paths)
    assert launcher.ended(lambda: gate_cache_key.main(["includes"])) == 0
    assert outputs(copy.out.read_text()) == {"kept": "false"}
    capfd.readouterr()
    with pytest.raises(SystemExit, match=r"^2$"):
        gate_cache_key.main(["includes", paths])
    assert "error: unrecognized arguments: " in capfd.readouterr().err


def test_includes_refuses_where_no_directory_is_stated(
    runner: Path,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The name is said, and nothing is written (#3859)."""
    as_task("gate")
    monkeypatch.delenv("DIRECTORIES", raising=False)
    assert launcher.ended(lambda: gate_cache_key.main(["includes"])) == 1
    assert capfd.readouterr() == ("", "gate: DIRECTORIES must be set\n")
    assert runner.read_text() == ""


def test_a_directory_mise_does_not_cache_in_is_red(
    copy: Copy, as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """Both are named, and the action to mend, though a copy is there (#3594)."""
    as_task("gate")
    (copy.cache / FETCHED[0]).mkdir(parents=True)
    elsewhere = Path("/elsewhere", FETCHED[1])
    assert copy.held(copy.cache / FETCHED[0], elsewhere) == 1
    out, err = capfd.readouterr()
    assert (out, copy.out.read_text()) == ("", "")
    assert err == (
        f"gate: mise caches in {copy.cache}, and the gate keeps {elsewhere}\n"
        "  .github/actions/mise-includes names the directory for each system\n"
    )


def test_a_mise_that_names_no_cache_is_refused(
    tmp_path: Path, store: standins.Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its status and its words; or the system's, where there is no mise."""
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(findings.RefusedError, match=r".") as missing:
        gate_cache_key.cache_directory()
    assert str(missing.value) == (
        "`mise cache path` could not run: [Errno 2] No such file or directory: 'mise'"
    )
    cached_in(store, tmp_path, "echo 'mise: no home' >&2; exit 3")
    with pytest.raises(findings.RefusedError, match=r".") as failed:
        gate_cache_key.cache_directory()
    assert str(failed.value) == "`mise cache path` exited 3"
    assert failed.value.detail == ("mise: no home",)


@pytest.mark.parametrize(
    ("printed", "said"),
    [
        (
            b"a\xff\n",
            (
                "`mise cache path` printed text that is not UTF-8: byte 1 cannot"
                " be decoded"
            ),
        ),
        (b"a\0b\n", "what `mise cache path` printed is not a path"),
        (b"\n", "`mise cache path` printed no directory"),
    ],
    ids=["no text", "no path", "nothing"],
)
def test_a_cache_directory_that_is_none_is_refused(
    printed: bytes, said: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What mise printed names no directory: said, never a traceback."""

    def run(argv: tuple[str, ...], **_: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(argv, 0, printed, b"")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(findings.RefusedError) as refused:
        gate_cache_key.cache_directory()
    assert str(refused.value) == said


def test_the_key_names_the_mise_on_the_machine(
    runner: Path, tmp_path: Path, store: standins.Store
) -> None:
    """Asked once and offline, and no workflow read: the tree has none (#3487)."""
    answer = {"version": "2027.1.2 linux-x64 (2027-01-09)", "dirs": {"data": DATA}}
    doctor(store, tmp_path / "git", json.dumps(answer))
    argv = ["tool", "mise-v2"]
    assert gate_cache_key.main(argv, now=WHEN) == 0
    assert (tmp_path / "git" / "asked").read_text() == "1\n"
    named = outputs(runner.read_text())["key"]
    assert named.startswith("mise-v2-linux-x64-ubuntu26-2027.1.2-p692-")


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
    runner: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows' environment holds IMAGEOS, and the key names the image (#3303)."""
    argv = ["tool", "mise-v2"]
    with monkeypatch.context() as windows:
        windows.setattr(os, "environ", WindowsEnviron(os.environ))
        assert gate_cache_key.main(argv, now=WHEN) == 0
    assert outputs(runner.read_text())["prefix"] == "mise-v2-linux-x64-ubuntu26-"


class Caller:
    """The tool key, over a caller's repository of the row's files."""

    def __init__(self, runner: Path, tmp_path: Path, env: support.Env) -> None:
        """Take the runner's outputs."""
        self.out = runner
        self.tmp = tmp_path
        self.env = env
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
        args = ["tool", "mise-v3", *argv]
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
        {**CALLER, "mise/include/base.toml": "[tools]\n"},
    ],
    ids=["a pin", "a lock", "a fragment", "asdf's file", "the canon's include"],
)
def test_a_mise_config_change_names_a_new_cache(
    files: dict[str, str], caller: Caller, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A changed or added config moves the key, and keeps the fallback."""
    before = caller.key(monkeypatch, CALLER)
    after = caller.key(monkeypatch, files)
    assert before["key"] != after["key"]
    assert before["prefix"] == after["prefix"]


def test_a_canon_bump_that_moves_no_tool_keeps_the_cache(
    caller: Caller, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The commit the belt is included at names nothing the cache holds (#1414)."""

    def included(sha: str, name: str = "base") -> dict[str, str]:
        at = "git::https://github.com/octo/canon.git//mise"
        text = (
            f'include = ["{at}/include/{name}.toml?ref={sha}"]\n'
            f'[task_config]\nincludes = ["{at}/tasks?ref={sha}"]\n'
        )
        return {**CALLER, "mise.toml": text}

    first, second = "a" * 40, "b" * 40
    assert caller.key(monkeypatch, included(first)) == caller.key(
        monkeypatch, included(second)
    )
    assert caller.key(monkeypatch, included(first)) != caller.key(
        monkeypatch, included(first, "rust")
    )


def test_what_is_left_out_of_a_config_is_the_commit_alone(
    tmp_path: Path, env: support.Env
) -> None:
    """Every other byte of the include is in the digest (#3459)."""
    entry = 'include = ["git::https://github.com/o/c.git//mise/tasks?ref={}"]\n'
    root = git_tree(tmp_path / "caller", {"mise.toml": entry.format("a" * 40)}, env())
    text = hashlib.sha256(entry.format("").encode()).hexdigest().encode()
    want = hashlib.sha256(b"mise.toml\0" + text + b"\n").hexdigest()
    assert gate_cache_key.config_digest(root) == want


@pytest.mark.usefixtures("runner")
def test_a_tracked_config_gone_from_disk_is_red_by_name(
    as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """The file that cannot be read is said, and no key is composed."""
    as_task("gate")
    gone = Path.cwd() / "mise.toml"
    gone.unlink()
    assert launcher.ended(lambda: gate_cache_key.main(["tool", "mise-v2"])) == 1
    assert capfd.readouterr() == (
        "",
        f"gate: [Errno 2] No such file or directory: '{gone}'\n",
    )


def test_an_untracked_mise_config_names_nothing(
    caller: Caller, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An untracked file is no part of the repository's configs (#1986)."""
    before = caller.key(monkeypatch, CALLER)
    (Path.cwd() / "mise.lock").write_text("[[tools.go]]\n")
    assert gate_cache_key.main(["tool", "mise-v3"], now=WHEN) == 0
    assert outputs(caller.out.read_text()) == before


def test_two_rows_of_a_run_name_two_caches(runner: Path) -> None:
    """By name: neither key is the other's, nor starts with its fallback."""
    named: list[dict[str, str]] = []
    for name in ("mise-v4-test-test-1", "mise-v4-test-test:doc-1"):
        assert gate_cache_key.main(["tool", name], now=WHEN) == 0
        named.append(outputs(runner.read_text()))
    unit, doc = named
    assert not unit["key"].startswith(doc["prefix"])
    assert not doc["key"].startswith(unit["prefix"])


def test_the_tool_cache_says_its_names(
    runner: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """One line on stdout: the key, its fallback and the path.

    No `now`: the period is the clock's, read around the call.
    """
    before = int(time.time()) // gate_cache_key.PERIOD_SECONDS
    status = launcher.ended(lambda: gate_cache_key.main(["tool", "mise-v2"]))
    after = int(time.time()) // gate_cache_key.PERIOD_SECONDS
    got = outputs(runner.read_text())
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert any(f"-p{period}-" in got["key"] for period in {before, after})
    assert out == (
        f"gate-cache-key: {got['key']} (fallback mise-v2-linux-x64-ubuntu26-,"
        f" of {DATA})\n"
    )


def test_a_tool_cache_that_cannot_be_named_is_one_finding(
    runner: Path,
    tmp_path: Path,
    store: standins.Store,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A mise that names no version: the reason, under the step's task, nothing else."""
    as_task("gate")
    doctor(store, tmp_path / "git", json.dumps({"dirs": {"data": DATA}}))
    status = launcher.ended(lambda: gate_cache_key.main(["tool", "mise-v2"]))
    out, err = capfd.readouterr()
    assert (status, out, runner.read_text()) == (1, "", "")
    assert err == (
        "gate: `mise doctor -J` did not name mise's version and data directory:"
        " version is not a string\n"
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
    store.toolchain(bin_dir / "rustc", f"#!/bin/sh\n{asked('-vV', script)}\n")
    return support.git_only(bin_dir)


# A Rust tree as edtf's was before pg19: one crate, one major.
TREE = {
    "Cargo.toml": '[package]\nname = "edtf"\n\n[features]\npg18 = []\n',
    "Cargo.lock": "version = 4\n",
    "mise.toml": '[tools]\nrust = "1.97.1"\n',
}

CARGO = ["cargo"]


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
    assert {"digest", "inputs", "content"} == set(got)
    assert out == (
        f"gate-cache-key: {got['digest']} for rustc 1.97.1 (6b00bc388 2026-08-05),"
        f" content {got['content']}\n"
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
    assert standins.unasked("rustc") in err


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
    broken = cargo.store.toolchain(Path(cargo.path) / "rustc", "no program\n")
    with pytest.raises(findings.RefusedError) as refused:
        gate_cache_key.rustc_verbose()
    assert str(refused.value) == f"[Errno 8] Exec format error: '{broken}'"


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
    """The belt's flags and variables reach cargo: its commit is an input."""

    def at(sha: str) -> dict[str, str]:
        entry = f"git::https://github.com/octo/canon.git//mise/tasks?ref={sha}"
        text = f'[task_config]\nincludes = ["{entry}"]\n'
        return {**TREE, "mise.toml": TREE["mise.toml"] + text}

    monkeypatch.chdir(cargo.tree(at("a" * 40)))
    first = launcher.ended(lambda: gate_cache_key.main(CARGO))
    before = cargo.written()
    monkeypatch.chdir(cargo.tree(at("b" * 40)))
    second = launcher.ended(lambda: gate_cache_key.main(CARGO))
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


# THE OWN CRATES' CODE (#3934), as the real cargo names the crates: two
# members of a workspace, and a document outside both.
OWN = ["cargo", "--own-crates"]
WORKSPACE = {
    "Cargo.toml": '[workspace]\nresolver = "3"\nmembers = ["crates/a", "crates/b"]\n',
    "Cargo.lock": "version = 4\n",
    "README.md": "The workspace.\n",
    "crates/a/Cargo.toml": '[package]\nname = "a"\nversion = "1.0.0"\n',
    "crates/a/src/lib.rs": "pub fn a() {}\n",
    "crates/b/Cargo.toml": '[package]\nname = "b"\nversion = "1.0.0"\n',
    "crates/b/src/lib.rs": "pub fn b() {}\n",
}


class Named:
    """The step that names a key, run in a tree of the repository's code."""

    def __init__(
        self, root: Path, git_env: dict[str, str], files: dict[str, str]
    ) -> None:
        """Track `files` under `root`."""
        self.root = git_tree(root / "workspace", files, git_env)
        self.out = root / "own-out"

    def write(self, name: str, text: str) -> None:
        """Write a file of the tree, tracked or not as it was."""
        (self.root / name).write_text(text)

    def step(self, *args: str) -> dict[str, str]:
        """Run the step.

        Returns:
            What it wrote.

        """
        self.out.write_text("")
        assert gate_cache_key.main(list(args)) == 0
        return outputs(self.out.read_text())


@pytest.fixture
def named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env) -> Named:
    """Stand in a workspace of two members.

    Returns:
        The workspace.

    """
    held = Named(tmp_path, env(), WORKSPACE)
    monkeypatch.chdir(held.root)
    monkeypatch.setenv("GITHUB_OUTPUT", str(held.out))
    return held


@pytest.mark.usefixtures("machine_pins")
def test_a_change_to_a_members_file_moves_content(named: Named) -> None:
    """The defect: a push that changes a crate named the entry before it."""
    before = named.step(*OWN)
    named.write("crates/b/src/lib.rs", "pub fn c() {}\n")
    after = named.step(*OWN)
    assert before["inputs"] == after["inputs"]
    assert before["content"] != after["content"]


@pytest.mark.usefixtures("machine_pins")
def test_a_change_outside_every_member_leaves_content(named: Named) -> None:
    """A document builds nothing, so it saves no entry again."""
    before = named.step(*OWN)
    named.write("README.md", "Another text.\n")
    assert named.step(*OWN) == before


@pytest.mark.usefixtures("machine_pins")
def test_an_untracked_file_in_a_member_leaves_content(named: Named) -> None:
    """A file CI never checks out is no source."""
    before = named.step(*OWN)
    named.write("crates/a/src/scratch.rs", "pub fn s() {}\n")
    assert named.step(*OWN) == before


@pytest.mark.usefixtures("machine_pins")
def test_content_is_the_inputs_and_the_sources(named: Named) -> None:
    """An underscore between, and every member's files in one order.

    No hyphen: the prune takes a key's last part, whole, for what moves
    (#3908).
    """
    got = named.step(*OWN)
    want = hashlib.sha256()
    for name in sorted(WORKSPACE):
        if name.startswith("crates/"):
            content = hashlib.sha256(WORKSPACE[name].encode()).hexdigest()
            want.update(f"{name}\0{content}\n".encode())
    assert got["content"] == f"{got['inputs']}_{want.hexdigest()}"
    assert "-" not in got["content"]


@pytest.mark.usefixtures("machine_pins")
def test_the_sources_are_read_where_the_tree_is(
    named: Named, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The root is the argument, for cargo and git alike."""
    here = gate_cache_key.crate_sources(named.root)
    monkeypatch.chdir(tmp_path)
    assert gate_cache_key.crate_sources(named.root) == here


@pytest.mark.parametrize(
    ("account", "said"),
    [
        ({"packages": []}, "workspace_root is not a string"),
        ({"workspace_root": "/w"}, "packages is not a list"),
        ({"workspace_root": "/w", "packages": [1]}, "a package is not an object"),
        (
            {"workspace_root": "/w", "packages": [{"name": "a"}]},
            "a package's manifest_path is not a string",
        ),
    ],
)
def test_an_account_that_places_no_member_is_refused(
    account: dict[str, object], said: str
) -> None:
    """Never a key over fewer crates than the entry holds."""
    with pytest.raises(findings.RefusedError) as refused:
        gate_cache_key.member_directories(account)
    assert str(refused.value) == said


@pytest.mark.usefixtures("machine_pins")
def test_a_cargo_that_cannot_name_the_workspace_is_a_refusal(named: Named) -> None:
    """A manifest that is no TOML: cargo's failure, and no key."""
    named.write("crates/b/Cargo.toml", "[package\n")
    with pytest.raises(findings.RefusedError, match=r"metadata .* exited 101$"):
        gate_cache_key.main(OWN)
    assert not named.out.exists()


# THE GO CACHES' KEY (#3934), as the real Go names a module's files: a package
# with an embedded file and a test, and a document no package names.
GO = ["go"]
MODULE = {
    "go.mod": "module example.org/m\n\ngo 1.21\n",
    "go.sum": "example.org/x v1.0.0 h1:AAAA=\n",
    "README.md": "The module.\n",
    "p/data/x.txt": "embedded\n",
    "p/other_windows.go": "package p\n",
    "p/p.go": (
        'package p\n\nimport _ "embed"\n\n//go:embed data/x.txt\nvar X string\n'
    ),
    "p/p_test.go": "package p\n",
    "q/q.go": "package q\n",
}
PACKAGE_FILES = [name for name in MODULE if name not in {"README.md", "go.sum"}]


@pytest.fixture
def module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env) -> Named:
    """Stand in a module of two packages.

    Returns:
        The module.

    """
    held = Named(tmp_path, env(), MODULE)
    monkeypatch.chdir(held.root)
    monkeypatch.setenv("GITHUB_OUTPUT", str(held.out))
    return held


@pytest.mark.usefixtures("machine_pins")
@pytest.mark.parametrize("name", PACKAGE_FILES)
def test_a_change_to_a_file_go_names_moves_content(module: Named, name: str) -> None:
    """A package's code, its tests, what it embeds, and the module's file."""
    before = module.step(*GO)
    module.write(name, MODULE[name] + "\n")
    after = module.step(*GO)
    assert before["inputs"] == after["inputs"]
    assert before["content"] != after["content"]


@pytest.mark.usefixtures("machine_pins")
def test_a_change_to_a_file_no_package_names_leaves_content(module: Named) -> None:
    """A document builds nothing, so it saves no entry again."""
    before = module.step(*GO)
    module.write("README.md", "Another text.\n")
    assert module.step(*GO) == before


@pytest.mark.usefixtures("machine_pins")
def test_a_change_to_go_sum_moves_inputs(module: Named) -> None:
    """Another set of modules is another entry's start."""
    before = module.step(*GO)
    module.write("go.sum", "example.org/x v1.1.0 h1:BBBB=\n")
    after = module.step(*GO)
    assert before["inputs"] != after["inputs"]
    assert before["content"].split("_")[1] == after["content"].split("_")[1]


@pytest.mark.usefixtures("machine_pins")
def test_the_go_content_is_the_inputs_and_the_sources(
    module: Named, capfd: pytest.CaptureFixture[str]
) -> None:
    """Spelled as cargo's: an underscore between, and no hyphen."""
    got = module.step(*GO)
    spelt = {
        name: f"{name}\0{hashlib.sha256(text.encode()).hexdigest()}\n".encode()
        for name, text in MODULE.items()
    }
    sources = hashlib.sha256(b"".join(spelt[name] for name in sorted(PACKAGE_FILES)))
    assert got["inputs"] == hashlib.sha256(spelt["go.sum"]).hexdigest()
    assert got["content"] == f"{got['inputs']}_{sources.hexdigest()}"
    assert "-" not in got["content"]
    said = f"gate-cache-key: content {got['content']} for the Go caches\n"
    assert capfd.readouterr() == (said, "")


@pytest.mark.usefixtures("machine_pins")
def test_a_module_below_the_root_is_read_where_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> None:
    """Its go.sum and its packages, each named from the tree's root."""
    below = {f"tools/{name}": text for name, text in MODULE.items()}
    held = Named(tmp_path, env(), below)
    monkeypatch.chdir(held.root)
    monkeypatch.setenv("GITHUB_OUTPUT", str(held.out))
    before = held.step(*GO)
    held.write("tools/go.sum", "")
    summed = held.step(*GO)
    held.write("tools/q/q.go", "package q\n\n")
    after = held.step(*GO)
    assert before["inputs"] != summed["inputs"] == after["inputs"]
    assert summed["content"] != after["content"]


@pytest.mark.usefixtures("machine_pins")
def test_the_go_sources_are_read_where_the_tree_is(
    module: Named, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The root is the argument, for Go and git alike."""
    here = gate_cache_key.go_sources(module.root)
    monkeypatch.chdir(tmp_path)
    assert gate_cache_key.go_sources(module.root) == here


@pytest.mark.usefixtures("machine_pins")
def test_a_go_that_cannot_list_the_packages_is_a_refusal(module: Named) -> None:
    """A `go.mod` that is none: Go's words, and no key."""
    module.write("go.mod", "not a module\n")
    with pytest.raises(findings.RefusedError) as refused:
        gate_cache_key.main(GO)
    assert str(refused.value) == (
        f"`go list -find -e -json ./...` exited 1 in {module.root.resolve()}"
    )
    said = "\n".join(refused.value.detail)
    assert "go.mod:1: unknown directive: not" in said
    assert not module.out.exists()


def test_go_is_asked_with_the_proxy_off(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever the job's own is: the gate is deterministic."""
    monkeypatch.setenv("GOPROXY", "https://proxy.golang.org")
    script = """[ "$GOPROXY $*" = "off list -find -e -json ./..." ] || exit 9
printf '{\\n"Dir": "%s"\\n}\\n{\\n"Dir": "%s"\\n}\\n' "$PWD" "$PWD" """
    cargo.stub("go", script)
    monkeypatch.chdir(cargo.tree({"go.mod": MODULE["go.mod"], "go.sum": ""}))
    assert gate_cache_key.main(GO) == 0
    assert set(cargo.written()) == {"inputs", "content"}


def test_a_file_go_names_that_is_gone_is_refused(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No key over fewer files than the entry is built from."""
    answer = r"""printf '{\n"Dir": "%s", "GoFiles": ["a.go"]\n}\n' "$PWD" """
    cargo.stub("go", answer)
    monkeypatch.chdir(cargo.tree({"go.mod": MODULE["go.mod"]}))
    with pytest.raises(findings.RefusedError, match=r"No such file .*a\.go'$"):
        gate_cache_key.main(GO)
    assert not cargo.written()


@pytest.mark.parametrize(
    ("package", "said"),
    [
        (1, "a package is not an object"),
        ({}, "a package's Dir is not a string"),
        ({"Dir": "/m", "GoFiles": 1}, "GoFiles is not a list"),
        ({"Dir": "/m", "GoFiles": [1]}, "a name in GoFiles is not a string"),
    ],
)
def test_a_package_described_otherwise_is_refused(package: object, said: str) -> None:
    """Each part of Go's answer the key is read from."""
    with pytest.raises(findings.RefusedError) as refused:
        gate_cache_key.package_files(package)
    assert str(refused.value) == said


def test_without_the_option_content_is_the_inputs(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """And cargo is not asked: this one fails whatever it is asked."""
    cargo.stub("cargo", "exit 9")
    monkeypatch.chdir(cargo.tree())
    assert gate_cache_key.main(CARGO) == 0
    got = cargo.written()
    assert got["content"] == got["inputs"]


def test_no_output_file_is_refused(monkeypatch: pytest.MonkeyPatch, data: Path) -> None:
    """The step's outputs have nowhere to go: refused by name."""
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    with pytest.raises(findings.RefusedError, match=r"^GITHUB_OUTPUT must be set$"):
        gate_cache_key.main(["built"])
    assert not data.exists()


def test_the_inputs_are_their_documented_digest(
    cargo: Cargo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The image, the toolchain, then each tracked input in order.

    Run from outside the tree: the root is the argument, not the working
    directory. No compiler and no `ldd` on PATH: each entry is absent.
    """
    tree = cargo.tree()
    monkeypatch.chdir(tmp_path)
    tools = "".join(f"{name}\0absent\n" for name in ("cc", "c++", "clang", "libc"))
    want = hashlib.sha256(f"ubuntu26\0{tools}".encode())
    for name in sorted(TREE):
        content = hashlib.sha256(TREE[name].encode()).hexdigest()
        want.update(f"{name}\0{content}\n".encode())
    got = gate_cache_key.cargo_inputs(tree, {"ImageOS": "ubuntu26"})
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


@pytest.mark.parametrize(
    ("name", "said"),
    [
        ("rustc", "rustc -vV"),
        ("cc", "cc --version"),
        ("xcrun", "xcrun --find clang"),
        ("ldd", "ldd --version"),
    ],
)
def test_a_tool_that_prints_no_text_is_red_by_name(
    toolchain: Cargo,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    name: str,
    said: str,
) -> None:
    """Bytes that are not UTF-8: refused by the command, never a traceback."""
    system_is(monkeypatch, "Darwin")
    toolchain.stub(name, r"printf 'a\377\n'")
    status = launcher.ended(lambda: gate_cache_key.main(CARGO))
    _out, err = capfd.readouterr()
    assert status == 1
    assert not toolchain.out.read_text()
    assert f"`{said}` printed text that is not UTF-8: byte 1 cannot be decoded" in err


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


def test_a_directory_is_named_by_sixteen_hex_of_its_compiler() -> None:
    """The cache key's digest cut to 16, another for another release (#1877)."""
    whole = hashlib.sha256(RUSTC.encode()).hexdigest()
    assert gate_cache_key.directory_digest(RUSTC) == whole[:16]
    bumped = RUSTC.replace("release: 1.97.1", "release: 1.100.0")
    assert gate_cache_key.directory_digest(bumped) != whole[:16]
