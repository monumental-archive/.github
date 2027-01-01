"""`belt scaffold-assembly` on a canon a row makes (#777, #2191, #2706, #2803).

Each row makes a small canon: a scaffold/ of a few stubs, every declined
one and every master the writer renders, the gate stub's master and a
LICENSE, tracked. A stub `mise` is first on PATH, and the caller's git
signs every commit with a gpg that fails. The stub logs each call with
where it ran and the environment it met, clones what it is told the
belt's address is when it is asked for the task list, writes a workflow
when fix:canon-files is run, keeps a copy of the assembled repository at
the next run, and fails a task the row names red after saying
twenty-five lines, laid out as mise 2026.12.20's `--output summary`
prints them and reported as its `--report-file` does (#3545). Every row
but the report's runs the command's `main` in this process. The task's
own file, over the canon's own scaffold/, is
tests/repo/test_scaffold_assembly.py's.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    canon_files,
    decoded,
    findings,
    launcher,
    own_config,
    scaffold_assembly,
    tracked,
)
from tests.support import shared as support
from tests.support.answering import Answer, Call, answering

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import standins

TASK = "lint:scaffold-assembly"
WRITER = "fix:canon-files"
FIXERS = ["fix:one", "fix:two"]
GATES = ["lint:one", "lint:three", "lint:two"]
# Each stub by its path under scaffold/, and the path it takes in a new
# repository.
STUBS = {
    ".github/canon.toml": ".github/canon.toml",
    canon_files.SETTINGS: canon_files.SETTINGS,
    "deny.toml": "deny.toml",
    "docs/guides/new-guide.md.stub": "docs/guides/new-guide.md",
    "mise-tasks/test": "mise-tasks/test",
}
ADDRESS = "https://github.com/monumental-archive/.github.git"
# A line of a mise config that names the belt, at a pin the repository
# writes in: a master's, and once assembled.
BELT = f'"git::{ADDRESS}//mise/include/{{}}.toml?ref={{}}", # {{}}\n'
CONFIGS = {"mise.toml": "base", "mise.rust.toml": "rust"}
GATE = ".github/workflows/ci.yml"
CALL = "    uses: monumental-archive/.github/.github/workflows/ci.yml@{} # {}\n"
LICENCE = "the canon's licence\n"
LOCK = "the canon's lock\n"
LOCKED = ".mise/locks/npm-x/1.0.0/aube-lock.yaml"
WRITTEN = "name: a workflow a new repository is written\n"
# What the probe adds beside the stubs, and what the writer writes.
PROBE = {
    "LICENSE": LICENCE,
    "mise.lock": LOCK,
    "mise.rust.lock": LOCK,
    LOCKED: LOCK,
    "package.json": scaffold_assembly.PACKAGE_JSON,
    "stryker.config.json": "{}\n",
    ".coverage-floor": "90\n",
    ".github/workflows/records.yml": WRITTEN,
    "src/ts/helper.ts": scaffold_assembly.HELPER,
    "src/ts/index.ts": scaffold_assembly.INDEX,
    "src/mts/helper.mts": scaffold_assembly.HELPER,
    "src/mts/index.mts": scaffold_assembly.INDEX,
}
ASSEMBLED = f"{TASK}: 7 stub(s) assembled into a scratch repository"
GREEN = f"{TASK}: 2 fixer(s) then 3 gate task(s), all green"
# The only git variables a call meets: every input git takes from the
# machine shut, and who commits in the scratch tree.
GIT = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_COUNT": "2",
    "GIT_CONFIG_KEY_0": "core.excludesFile",
    "GIT_CONFIG_VALUE_0": "/dev/null",
    "GIT_CONFIG_KEY_1": "core.attributesFile",
    "GIT_CONFIG_VALUE_1": "/dev/null",
    "GIT_ATTR_NOSYSTEM": "1",
    "GIT_TEMPLATE_DIR": "",
    "GIT_AUTHOR_NAME": "scaffold probe",
    "GIT_AUTHOR_EMAIL": "probe@invalid",
    "GIT_COMMITTER_NAME": "scaffold probe",
    "GIT_COMMITTER_EMAIL": "probe@invalid",
}
# The stub mise, its listing, status and red tasks beside it. A red task
# says a mise warning among its last twenty lines and one line on stderr;
# what it said is printed together, under its name, and mise's own account
# of the run comes last. A run the row breaks ends at once, its report the
# row's text, or none.
MISE = """\
import json, os, shutil, subprocess, sys
from pathlib import Path
here = Path(__file__).parent
args = sys.argv[1:]
met = ("MISE_C", "MISE_GIX", "MISE_LIBGIT2", "MISE_OFFLINE", "MISE_TRUSTED", "GIT_")
with (here / "calls").open("a") as calls:
    env = {k: v for k, v in os.environ.items() if k.startswith(met)}
    calls.write(json.dumps({"args": args, "cwd": os.getcwd(), "env": env}) + "\\n")
if args == ["tasks", "ls", "--hidden", "--json"]:
    address = "https://github.com/monumental-archive/.github.git"
    subprocess.run(["git", "clone", "-q", address, here / "belt"], check=True)
    print("stub mise: listing", file=sys.stderr)
    print((here / "listing").read_text())
    sys.exit(int((here / "status").read_text()))
*flags, report = args[:4]
if flags != ["run", "--continue-on-error", "--output=summary"]:
    sys.exit(f"stub mise: no command {args}")
if (here / "broken").exists():
    print("stub mise: no such setting", flush=True)
    if text := (here / "broken").read_text():
        Path(report.removeprefix("--report-file=")).write_text(text)
    sys.exit(4)
tasks = " ".join(args[4:]).split(" ::: ")
if "fix:canon-files" not in tasks and not (here / "assembled").exists():
    shutil.copytree(".", here / "assembled")
if "fix:canon-files" in tasks:
    # The writer finds the stubs tracked, and nothing written yet.
    if b"deny.toml" not in subprocess.check_output(["git", "ls-files"]):
        sys.exit("stub mise: the tree is not tracked")
    Path(".github/workflows/records.yml").write_text(
        "name: a workflow a new repository is written\\n"
    )
red = [task for task in tasks if task in (here / "red").read_text().split()]
for task in tasks:
    if task not in red:
        print(f"[{task}] passed in 1.0ms", flush=True)
        continue
    for i in range(25):
        if i == 10:
            print(f"[{task}] mise WARN a warning nobody asked for", flush=True)
        stream = sys.stderr if i == 23 else sys.stdout
        print(f"[{task}] {task} said {i}", file=stream, flush=True)
ended = [{"name": t, "status": "failed" if t in red else "passed"} for t in tasks]
# In the order they started, which is no order a reader may count on.
report = Path(report.removeprefix("--report-file="))
report.write_text(json.dumps({"tasks": ended[::-1]}))
print("Finished in 1.0ms", flush=True)
if red:
    print(f"ERROR {len(red)} task(s) failed:", flush=True)
    for task in red:
        print(f"[{task}] exited with status 1", flush=True)
    print(f"[{red[0]}] ERROR task failed", flush=True)
    sys.exit(1)
"""


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def spoke(task: str, *closing: str) -> list[str]:
    """Say what a red task's finding prints.

    `closing` is what mise says of the task after its exit status.

    Returns:
        The finding's lines: the last twenty under the task's name, the
        name and mise's warning left out.

    """
    ended = [f"{task} said {i}" for i in range(25)]
    ended += ["exited with status 1", *closing]
    return [f"{TASK}: {task} spoke:", *(f"    {line}" for line in ended[-20:])]


class Canon:
    """A small canon, the stub mise's answers, and what the stub saw."""

    def __init__(self, root: Path) -> None:
        """Name the canon and the stub's directory under `root`."""
        self.tree = root / "canon"
        self.bin = root / "bin"
        self.home = root / "home"

    def answer(self, *tasks: str, status: int = 0, red: tuple[str, ...] = ()) -> None:
        """Have the stub list `tasks`, exit `status`, and fail each `red` one."""
        (self.bin / "listing").write_text(support.listing(*tasks))
        (self.bin / "status").write_text(str(status))
        (self.bin / "red").write_text(" ".join(red))

    def breaks(self, report: str = "") -> None:
        """Have the stub end a run at once, with this report or none."""
        (self.bin / "broken").write_text(report)

    def calls(self) -> list[dict[str, object]]:
        """Read every call the stub met.

        Returns:
            One record per call, in order; none when it was never called.

        """
        log = self.bin / "calls"
        lines = log.read_bytes().splitlines() if log.exists() else []
        return [decoded.as_object(decoded.load_json(x), "a call") for x in lines]

    def ran(self) -> list[list[str]]:
        """Name the tasks of each run the stub was started for.

        Returns:
            One list of task names for each start, in order.

        """
        args = [decoded.as_array(call["args"], "args") for call in self.calls()]
        return [
            [str(word) for word in words[4:] if word != ":::"]
            for words in args
            if words[0] == "run"
        ]

    def git(self, *argv: str, tree: str = "assembled") -> str:
        """Ask git of the copy of the assembled repository, or of the belt.

        Returns:
            What git printed.

        """
        return subprocess.run(
            ["git", "-C", str(self.bin / tree), *argv],
            env=support.environment(),
            capture_output=True,
            text=True,
            check=True,
        ).stdout


@pytest.fixture
def canon(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
) -> Canon:
    """Make the canon, and stand in it as the task does, the stub mise on PATH.

    Returns:
        The canon, its stub listing two fixers, three gate tasks and
        two tasks that are neither, out of order.

    """
    made = Canon(tmp_path)
    files = {
        "LICENSE": LICENCE,
        "mise.lock": LOCK,
        "mise.rust.lock": LOCK,
        LOCKED: LOCK,
        "workflow-templates/ci.yml": CALL.format("a" * 40, "v1.2.3"),
        **{f"scaffold/{name}": f"{name}\n" for name in STUBS},
        **{f"scaffold/{name}": f"{name}\n" for name in scaffold_assembly.DECLINED},
        **{f"scaffold/{name}": f"{name}\n" for name in canon_files.RENDERED},
        f"scaffold/{canon_files.STATEMENT}": "<repo>\n",
        **{
            f"scaffold/{name}": BELT.format(belt, "<sha>", "vX.Y.Z")
            for name, belt in CONFIGS.items()
        },
    }
    for name, text in files.items():
        path = made.tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    # Executable, as the canon's own is.
    test = "scaffold/mise-tasks/test"
    store.plant(made.tree / test, files[test])
    track(made.tree)
    store.plant(made.bin / "mise", f"#!{sys.executable}\n{MISE}")
    made.answer(*reversed(GATES), "ci", *reversed(FIXERS), "audit:one")
    # A caller whose git signs with a gpg that fails: never the probe's.
    made.home.mkdir()
    (made.home / ".gitconfig").write_text(
        "[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = false\n"
    )
    monkeypatch.setenv("HOME", str(made.home))
    monkeypatch.setenv("PATH", f"{made.bin}:{os.environ['PATH']}")
    monkeypatch.chdir(made.tree)
    return made


@pytest.fixture
def run(capfd: pytest.CaptureFixture[str]) -> Callable[[], tuple[int, str, str]]:
    """Give a row the command, ended as the launcher ends it.

    Returns:
        A call to it: its status, then what it printed to stdout and to
        stderr.

    """

    def ended() -> tuple[int, str, str]:
        status = launcher.ended(lambda: scaffold_assembly.main([]))
        return status, *capfd.readouterr()

    return ended


def test_a_tree_with_no_tracked_scaffold_is_skipped(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    run: Callable[[], tuple[int, str, str]],
) -> None:
    """A scaffold/ on disk that git does not track is not the canon: a skip."""
    (tmp_path / "README.md").write_text("x\n")
    track(tmp_path)
    (tmp_path / "scaffold").mkdir()
    (tmp_path / "scaffold/untracked.md").write_text("x\n")
    monkeypatch.chdir(tmp_path)
    assert run() == (
        0,
        f"{TASK}: no tracked scaffold/, not the canon, skipped\n",
        "",
    )


@pytest.mark.usefixtures("canon")
def test_the_green_run_reports(run: Callable[[], tuple[int, str, str]]) -> None:
    """All green: the report, then how many tasks ran."""
    status, out, err = run()
    declined = [
        f"  not assembled: {stub} — {why}"
        for stub, why in scaffold_assembly.DECLINED.items()
    ]
    # mise's own words on a listing are not the run's: stderr is empty.
    assert (status, err) == (0, "")
    assert out.splitlines() == [
        ASSEMBLED,
        *declined,
        *scaffold_assembly.REPORT.splitlines(),
        GREEN,
    ]


def test_mise_starts_once_a_phase(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """The writer, then every fixer in one start, then every gate task in one."""
    assert run()[0] == 0
    assert canon.ran() == [[WRITER], FIXERS, GATES]


def test_every_call_to_mise_is_in_the_scratch_tree_under_this_belt(
    canon: Canon,
    run: Callable[[], tuple[int, str, str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The listing and each task: the scratch tree, trusted, offline (#3753)."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    assert run()[0] == 0
    listing, *calls = canon.calls()
    cwd = listing["cwd"]
    assert isinstance(cwd, str)
    assert Path(cwd).name == "repository"
    assert Path(cwd).parent.parent == scratch
    env = {
        "MISE_CACHE_DIR": str(Path(cwd).parent / "cache"),
        "MISE_COLOR": "0",
        "MISE_CONFIG_DIR": str(Path(cwd).parent / "conf"),
        "MISE_OFFLINE": "1",
        "MISE_TRUSTED_CONFIG_PATHS": cwd,
        **GIT,
    }
    report = f"--report-file={Path(cwd).parent / 'ended.json'}"
    started = ["run", "--continue-on-error", "--output=summary", report]
    # The first is told where the belt's address is, and may ask.
    belt = {
        "GIT_CONFIG_COUNT": "3",
        "GIT_CONFIG_KEY_2": f"url.file://{Path(cwd).parent}/canon.insteadOf",
        "GIT_CONFIG_VALUE_2": ADDRESS,
        "MISE_GIX": "false",
        "MISE_LIBGIT2": "false",
        "MISE_OFFLINE": "0",
    }
    asked = ["tasks", "ls", "--hidden", "--json"]
    assert listing == {"args": asked, "cwd": cwd, "env": env | belt}
    assert calls == [
        {"args": args, "cwd": cwd, "env": env}
        for args in (
            [*started, WRITER],
            [*started, "fix:one", ":::", "fix:two"],
            [*started, "lint:one", ":::", "lint:three", ":::", "lint:two"],
        )
    ]
    assert not list(scratch.iterdir()), "the scratch tree outlives the run"


def test_the_assembled_repository_is_the_stubs_and_the_probe(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """Each stub at its path, `.stub` stripped, the probe's files, no master.

    But the settings and the mise configs, which mise starts none of the
    belt's tasks without (#3598, #3860). Each config names the belt at one
    commit, the gate stub's.
    """
    assert run()[0] == 0
    assembled = canon.bin / "assembled"
    expected = {path: f"{stub}\n" for stub, path in STUBS.items()} | PROBE
    sha = canon.git("rev-parse", "HEAD", tree="belt").strip()
    expected[GATE] = CALL.format(sha, "v0.0.0")
    for name, belt in CONFIGS.items():
        expected[name] = BELT.format(belt, sha, "v0.0.0")
    listed = canon.git("ls-files").splitlines()
    assert {name: (assembled / name).read_text() for name in listed} == expected
    assert os.access(assembled / "mise-tasks/test", os.X_OK)
    assert list((assembled / "node_modules").iterdir()) == []


def test_the_belt_is_the_canons_tracked_files_as_they_are_on_disk(
    canon: Canon, run: Callable[[], tuple[int, str, str]], track: support.Track
) -> None:
    """Changed and not committed; one an ignore file names too; no stray (#3860)."""
    (canon.tree / ".gitignore").write_text("*.lock\n")
    track(canon.tree)
    (canon.tree / "LICENSE").write_text("changed\n")
    (canon.tree / "stray").write_text("x\n")
    assert run()[0] == 0
    names = canon.git("ls-files", tree="belt").splitlines()
    assert names == tracked.tracked()
    assert "mise.lock" in names
    assert (canon.bin / "belt/LICENSE").read_text() == "changed\n"


def test_a_cached_lints_sandbox_opens_what_mise_fetched(
    canon: Canon, run: Callable[[], tuple[int, str, str]], track: support.Track
) -> None:
    """A local config lists it first, over the master's, and git tracks none."""
    stub = canon.tree / "scaffold/mise.linux.toml"
    stub.write_text('allow_read = [\n  "a",\n]\n')
    track(canon.tree)
    assert run()[0] == 0
    assert "mise.linux.local.toml" not in canon.git("ls-files").splitlines()
    text = (canon.bin / "assembled/mise.linux.local.toml").read_text()
    cache = decoded.as_object(canon.calls()[0]["env"], "env")["MISE_CACHE_DIR"]
    assert text == f'allow_read = [\n  "{cache}",\n  "a",\n]\n'


def test_the_scratch_commit_is_the_probes(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """One commit on main, the probe's own, signed off and never signed."""
    assert run()[0] == 0
    probe = "scaffold probe <probe@invalid>"
    assert canon.git("log", "--format=%D%n%an <%ae>%n%cn <%ce>%n%B") == (
        f"HEAD -> main\n{probe}\n{probe}\n"
        "chore: assemble a repository from the scaffold\n\n"
        f"Signed-off-by: {probe}\n\n"
    )


@pytest.mark.parametrize("name", [".gitconfig", ".config/git/ignore"])
def test_the_callers_ignore_file_leaves_no_stub_out(
    canon: Canon, run: Callable[[], tuple[int, str, str]], name: str
) -> None:
    """An ignore file, configured or the per-user default: nothing is missing."""
    ignore = canon.home / ".config/git/ignore"
    ignore.parent.mkdir(parents=True)
    ignore.write_text("deny.toml\nsrc/\n")
    if name == ".gitconfig":
        named = ignore.rename(canon.home / "ignore")
        (canon.home / name).write_text(f"[core]\n\texcludesFile = {named}\n")
    assert run()[0] == 0
    assert set(canon.git("ls-files").splitlines()) == {
        *CONFIGS,
        GATE,
        *STUBS.values(),
        *PROBE,
    }


def test_the_callers_attributes_change_no_stub(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """A per-user attributes file normalising line ends: a stub's are kept."""
    attributes = canon.home / ".config/git/attributes"
    attributes.parent.mkdir(parents=True)
    attributes.write_text("deny.toml text\n")
    (canon.tree / "scaffold/deny.toml").write_bytes(b"[graph]\r\n")
    assert run()[0] == 0
    assert canon.git("ls-files", "--eol", "deny.toml").startswith("i/crlf ")


def test_the_scratch_repository_is_copied_from_no_template(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """The template git ships brings no hook and no exclude file."""
    assert run()[0] == 0
    git_dir = canon.bin / "assembled/.git"
    assert not (git_dir / "hooks").exists()
    assert not (git_dir / "info/exclude").exists()


def test_the_inner_mise_is_held_to_no_gates_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The gate's job holds every mise to one; this reads its own tree's (#3550)."""
    monkeypatch.setenv("PLANTED", "kept")
    held = own_config.held(Path("/temp/gate-config"), Path("/work/repo"))
    for name, value in held.items():
        monkeypatch.setenv(name, value)
    env = scaffold_assembly.clean()
    assert env["PLANTED"] == "kept"
    assert env.keys() & held.keys() == set()


def test_the_inner_mise_is_given_no_environment_of_the_tasks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The task's own are on for its tools; each task inside names its own (#3753)."""
    monkeypatch.setenv("MISE_ENV", "rust,go")
    assert "MISE_ENV" not in scaffold_assembly.clean()


def test_the_inner_mise_is_told_of_no_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """The run is another repository's: a clone has none of its variables (#3906)."""
    for name in ("GITHUB_EVENT_NAME", "GITHUB_EVENT_PATH", "GITHUB_REPOSITORY"):
        monkeypatch.setenv(name, "the outer run's")
    env = scaffold_assembly.clean()
    assert [name for name in env if name.startswith("GITHUB_")] == []


def test_an_inherited_git_variable_is_scrubbed(
    canon: Canon,
    run: Callable[[], tuple[int, str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The calling repository's variables reach no git and no task.

    A hook of the caller's exports where its repository is, and
    `git -c` its settings: here one that has git refuse every commit.
    """
    git_dir = canon.tree / ".git"
    monkeypatch.setenv("GIT_DIR", str(git_dir))
    monkeypatch.setenv("GIT_WORK_TREE", str(canon.tree))
    monkeypatch.setenv("GIT_INDEX_FILE", str(git_dir / "index"))
    monkeypatch.setenv("GIT_CONFIG_PARAMETERS", "'commit.cleanup'='none such'")
    index = (git_dir / "index").read_bytes()
    status, _, err = run()
    assert (status, err) == (0, "")
    for call in canon.calls():
        met = decoded.as_object(call["env"], "env")
        git = {name for name in met if name.startswith("GIT_")}
        assert git - {"GIT_CONFIG_KEY_2", "GIT_CONFIG_VALUE_2"} == GIT.keys()
    assert "package.json" in canon.git("ls-files").splitlines()
    assert (git_dir / "index").read_bytes() == index
    # The caller's tree was tracked, never committed: still no commit.
    assert not list((git_dir / "refs/heads").iterdir())


def test_a_stub_gone_from_disk_is_not_assembled(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """A deletion not yet committed is an edit: the rest is assembled (#4011)."""
    (canon.tree / "scaffold/mise-tasks/test").unlink()
    status, out, err = run()
    assert (status, err) == (0, "")
    assert out.splitlines()[0] == ASSEMBLED.replace("7 stub(s)", "6 stub(s)")
    assert "mise-tasks/test" not in canon.git("ls-files").splitlines()
    assert "scaffold/mise-tasks/test" not in (
        canon.git("ls-files", tree="belt").splitlines()
    )


def test_a_stub_that_is_a_link_is_assembled_as_what_it_names(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """A tracked link is no file gone from disk: its stub is a file."""
    stub = canon.tree / "scaffold/deny.toml"
    stub.rename(canon.tree / "deny.toml")
    stub.symlink_to(canon.tree / "deny.toml")
    status, out, err = run()
    assert (status, err) == (0, "")
    assert out.splitlines()[0] == ASSEMBLED
    assert canon.git("show", "HEAD:deny.toml") == "deny.toml\n"
    assert canon.git("ls-files", "-s", "deny.toml").startswith("100644 ")


@pytest.mark.parametrize("name", ["LICENSE", "mise.lock", "workflow-templates/ci.yml"])
def test_a_file_the_assembly_needs_gone_from_disk_is_red(
    name: str, canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """A file it takes by name: red, naming it, mise never asked."""
    (canon.tree / name).unlink()
    said = f"{TASK}: {name}: could not be copied: No such file or directory\n"
    assert run() == (1, "", said)
    assert canon.calls() == []


def test_a_tracked_file_that_cannot_be_copied_is_red(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """A directory in the place of one it only serves: red, mise never asked."""
    declined = canon.tree / "scaffold/CITATION.cff"
    declined.unlink()
    declined.mkdir()
    said = f"{TASK}: scaffold/CITATION.cff: could not be copied: Is a directory\n"
    assert run() == (1, "", said)
    assert canon.calls() == []


def test_a_commit_git_refuses_is_red(tmp_path: Path) -> None:
    """An empty scratch tree, which git has nothing to commit in: red."""
    assert not scaffold_assembly.git(tmp_path, "init", "-q")
    said = "^the scratch repository could not be committed$"
    with pytest.raises(findings.RefusedError, match=said):
        scaffold_assembly.git(tmp_path, "commit", "-q", "-m", "x")


def test_a_red_writer_stops_before_the_commit(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """The canon's files cannot be written: its last lines, nothing else run."""
    canon.answer(*FIXERS, *GATES, red=(WRITER,))
    status, out, err = run()
    assert status == 1
    assert GREEN not in out
    assert err.splitlines() == [
        *spoke(WRITER, "ERROR task failed"),
        f"{TASK}: {WRITER} failed on scaffold/.github/canon.toml",
    ]
    assert canon.ran() == [[WRITER]]


def test_a_mise_that_cannot_list_is_red_by_its_words(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """A mise that cannot list tasks is red in its words, not "no fixer"."""
    canon.answer(*FIXERS, status=3)
    status, out, err = run()
    assert status == 1
    assert err == (
        f"{TASK}: 'mise tasks ls --hidden --json' failed (exit 3): stub mise: listing\n"
    )
    assert out.splitlines()[0] == ASSEMBLED
    assert canon.ran() == []


def test_a_run_mise_ends_before_any_task_is_red_by_its_words(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """No report and no task to name: mise's own words, and nothing after."""
    canon.breaks()
    status, _, err = run()
    assert (status, err.splitlines()) == (
        1,
        [
            f"{TASK}: 'mise run' failed (exit 4), and no task did:",
            "  stub mise: no such setting",
        ],
    )
    assert canon.ran() == [[WRITER]]


@pytest.mark.parametrize(
    ("report", "said"),
    [
        ("[]", "mise's report is not an object"),
        ('{"tasks": {}}', "mise's report's tasks is not a list"),
        ('{"tasks": ["lint:one"]}', "a task of mise's report is not an object"),
        (
            '{"tasks": [{"status": "failed"}]}',
            "a task's name in mise's report is not a string",
        ),
    ],
)
def test_a_report_of_another_shape_is_red_by_name(
    canon: Canon, run: Callable[[], tuple[int, str, str]], report: str, said: str
) -> None:
    """A report this cannot read is refused, never read as no task red."""
    canon.breaks(report)
    status, _, err = run()
    assert (status, err) == (1, f"{TASK}: {said}\n")
    assert canon.ran() == [[WRITER]]


def test_no_fixer_is_red(canon: Canon, run: Callable[[], tuple[int, str, str]]) -> None:
    """No fix:* task to run: a run that checked nothing is red."""
    canon.answer(*GATES)
    status, _, err = run()
    assert (status, err) == (
        1,
        f"{TASK}: the belt named no fix:* tasks inside the assembled repo\n",
    )
    assert canon.ran() == [[WRITER]]


def test_no_gate_task_is_red(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """Fixers but no lint:* task: red after the fixers ran."""
    canon.answer(*FIXERS)
    status, _, err = run()
    assert (status, err) == (
        1,
        f"{TASK}: the belt named no lint:* tasks inside the assembled repo\n",
    )
    assert canon.ran() == [[WRITER], FIXERS]


def test_a_red_fixer_stops_before_the_gate(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """A fixer speaks: every fixer still runs, its last lines, no gate task."""
    canon.answer(*FIXERS, *GATES, red=("fix:one",))
    status, out, err = run()
    assert status == 1
    assert GREEN not in out
    assert err.splitlines() == [
        *spoke("fix:one", "ERROR task failed"),
        f"{TASK}: a fixer failed on a repository built from scaffold/",
    ]
    assert canon.ran() == [[WRITER], FIXERS]


def test_a_red_gate_names_every_task_that_spoke(
    canon: Canon, run: Callable[[], tuple[int, str, str]]
) -> None:
    """Two gate tasks speak: the one between still runs, then the gate's red."""
    canon.answer(*FIXERS, *GATES, red=("lint:one", "lint:two"))
    status, out, err = run()
    assert status == 1
    assert GREEN not in out
    assert err.splitlines() == [
        *spoke("lint:one", "ERROR task failed"),
        *spoke("lint:two"),
        f"{TASK}: a repository built from scaffold/ fails the org's gate",
        (
            "  the task above is what spoke — a red is a defect in scaffold/"
            " only if the task"
        ),
        "  is judging a stub; read what it said before changing anything",
    ]
    assert canon.ran() == [[WRITER], FIXERS, GATES]


def test_an_argument_is_a_usage_error(
    canon: Canon, capfd: pytest.CaptureFixture[str]
) -> None:
    """The command takes no argument: argparse's exit 2, nothing run."""
    with pytest.raises(SystemExit) as ended:
        scaffold_assembly.main(["extra"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (support.USAGE, "")
    assert (
        err.splitlines()[-1]
        == "belt scaffold-assembly: error: unrecognized arguments: extra"
    )
    assert canon.calls() == []


def test_the_report_is_flushed_before_the_tasks_run(
    flushed: Callable[[], support.Flushed],
) -> None:
    """Every line of the report is out before an inner task starts."""
    out = flushed()
    scaffold_assembly.report(3)
    assert out.getvalue().startswith(
        f"{TASK}: 3 stub(s) assembled into a scratch repository\n"
    )
    assert out.at[-1] == out.getvalue()


def test_a_failed_task_is_named_beside_one_whose_words_are_not_utf8(
    tmp_path: Path,
) -> None:
    """What mise printed is only shown: no byte of it hides a finding (#3679)."""
    inner = scaffold_assembly.Inner(tmp_path / "repository", tmp_path / "conf")
    inner.tree.mkdir()
    red = ["lint:one", "lint:two"]

    def mise(_: Call) -> Answer:
        ended = [{"name": task, "status": "failed"} for task in red]
        inner.ended.write_text(json.dumps({"tasks": ended}))
        return Answer(1, b"[lint:one] a\rb \xff\n[lint:two] red\n")

    with answering(mise) as tools:
        assert not inner.green(red)
    assert tools.err == (
        f"{TASK}: lint:one spoke:\n    a\rb \\xff\n{TASK}: lint:two spoke:\n    red\n"
    )
