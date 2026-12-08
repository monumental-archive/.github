"""Table tests for the Rust property tasks and the belt's seed (#1930).

`belt rust-properties` is called in process, from a planted git tree.
`mise` is a STUB on PATH, a child as the real one is: the audit runs
the repository's own `test` task through it, and the stub records each
call, the ORG_PROPERTY_SEED it was handed and whether a PROPTEST_CASES
reached it. The task files (#2189) keep one shell step, the skip where
no Cargo.lock is tracked, and run by bash for that. What proptest does
with the seed the belt's `[env]` hands it was measured on real crates
and is recorded in docs/tooling-verdicts.md; the rows here hold the two
`[env]` lines to exactly what was measured.

Each red row asserts its message, not just the exit status: a planted
row scored on exit alone can pass for the wrong reason.
"""

import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from belt import decoded, typed_std, workflow_yaml
from belt import rust_properties as rp
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from pathlib import Path

# Two unset runs, each drawing its own seed.
DRAWS = 2

CANON = support.CANON
CONFIG = decoded.load_toml((CANON / "mise" / "config.toml").read_bytes())
LINT = "lint:rust-properties"
AUDIT = "audit:rust-properties"
SKIP_LINT = "lint:rust-properties: no tracked Cargo.lock locks proptest, skipped\n"
SKIP_AUDIT = "audit:rust-properties: no tracked Cargo.lock locks proptest, skipped\n"
PROFILES = [("lint", SKIP_LINT), ("audit", SKIP_AUDIT)]
# The stub's calls where it must never have been called.
NONE: list[str] = []
SLOW = (
    "lint:rust-properties: proptest below 1.7.0 ignores PROPTEST_RNG_SEED,"
    " so the gate's seed never reaches it:\n"
)
UPDATE = "  update proptest to 1.7.0 or later (cargo update -p proptest)\n"


def lock(*packages: tuple[str, str]) -> str:
    """Write a Cargo.lock holding the packages.

    Returns:
        The lock file's text.

    """
    entries = "".join(
        f'\n[[package]]\nname = "{name}"\nversion = "{version}"\n'
        for name, version in packages
    )
    return f"version = 4\n{entries}"


# A tree whose one lock holds proptest at what edtf locks.
LOCKED = {"Cargo.lock": lock(("proptest", "1.12.0"))}

# The repository's mise: records each call and what `run test` was
# handed, lists a `test` task to `tasks ls` with STUB_HAS_TEST (or
# cannot list with STUB_LS_FAILS), and exits STUB_EXIT from `run test`.
STUB = """\
#!/usr/bin/env bash
out="${STUB_OUT:?}"
echo "$*" >> "${out}/calls"
if [[ $* == "tasks ls --hidden --json" ]]; then
  [[ -z ${STUB_LS_FAILS:-} ]] || { echo "mise ERROR no config" >&2; exit 1; }
  if [[ ${STUB_HAS_TEST:-1} == 1 ]]; then echo '[{"name": "test"}]'; else echo '[]'; fi
  exit
fi
echo "${ORG_PROPERTY_SEED-unset}" > "${out}/seed"
echo "${PROPTEST_CASES-unset}" > "${out}/cases"
exit "${STUB_EXIT:-0}"
"""


@dataclass(frozen=True)
class Ran:
    """A finished command: exit status, output, and what the stub saw."""

    returncode: int
    stdout: str
    stderr: str
    calls: list[str]
    seed: str | None
    cases: str | None


@dataclass(frozen=True)
class Tree:
    """A planted repository with the stub mise first on PATH."""

    root: Path
    out: Path
    monkeypatch: pytest.MonkeyPatch
    capfd: pytest.CaptureFixture[str]

    def run(self, profile: str, **env: str) -> Ran:
        """Run `belt rust-properties <profile>` in process in the tree.

        Returns:
            The exit status, stdout and stderr, and the stub's records.

        """
        for name, value in env.items():
            self.monkeypatch.setenv(name, value)
        self.monkeypatch.chdir(self.root)
        code = rp.main([profile])
        said = self.capfd.readouterr()
        calls, seed, cases = (self.out / n for n in ("calls", "seed", "cases"))
        return Ran(
            returncode=code,
            stdout=said.out,
            stderr=said.err,
            calls=calls.read_text().splitlines() if calls.exists() else [],
            seed=seed.read_text().strip() if seed.exists() else None,
            cases=cases.read_text().strip() if cases.exists() else None,
        )


def planted(
    files: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> Tree:
    """Plant the files as a tracked tree and the stub mise on PATH.

    Returns:
        The tree, ready to run the command in.

    """
    root, out, stubs = tmp_path / "repo", tmp_path / "out", tmp_path / "bin"
    for d in (root, out, stubs):
        d.mkdir()
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    track(root)
    stub = stubs / "mise"
    stub.write_text(STUB)
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STUB_OUT", str(out))
    monkeypatch.setenv("ORG_FINDINGS", "")
    monkeypatch.delenv("ORG_PROPERTY_SEED", raising=False)
    monkeypatch.delenv("PROPTEST_CASES", raising=False)
    return Tree(root, out, monkeypatch, capfd)


# Plants a tracked tree of the files given, the stub mise on PATH.
Planter = Callable[[dict[str, str]], Tree]


@fixture
def tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> Planter:
    """Give a row the planter of a tracked tree.

    Returns:
        The planter.

    """

    def plant(files: dict[str, str]) -> Tree:
        return planted(files, tmp_path, monkeypatch, capfd, track)

    return plant


# lint:rust-properties: a proptest that ignores the seed is red.
def test_proptest_below_1_7_is_red_by_file_and_version(tree: Planter) -> None:
    """1.6.0 predates PROPTEST_RNG_SEED."""
    got = tree({
        "crates/a/Cargo.lock": lock(("proptest", "1.6.0"), ("rand", "0.9.0"))
    }).run("lint")
    assert (got.returncode, got.stdout) == (1, "")
    assert got.stderr == (
        f"{SLOW}  crates/a/Cargo.lock: proptest 1.6.0 is below 1.7.0\n{UPDATE}"
    )


def test_a_pre_release_of_1_7_is_red(tree: Planter) -> None:
    """A pre-release sorts below its release."""
    got = tree({"Cargo.lock": lock(("proptest", "1.7.0-alpha.1"))}).run("lint")
    assert got.returncode == 1, got.stderr
    assert got.stderr == (
        f"{SLOW}  Cargo.lock: proptest 1.7.0-alpha.1 is below 1.7.0\n{UPDATE}"
    )


@pytest.mark.parametrize("version", ["1.7.0", "1.12.0"])
def test_1_7_and_1_12_are_green(version: str, tree: Planter) -> None:
    """The first release that reads the seed, and what edtf locks."""
    got = tree({"Cargo.lock": lock(("proptest", version))}).run("lint")
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == (
        f"lint:rust-properties: Cargo.lock: proptest {version}, reads the belt's seed\n"
    )
    assert got.calls == NONE


def test_one_old_lock_among_good_ones_is_red(tree: Planter) -> None:
    """Every lock is read, not the first."""
    got = tree({
        "Cargo.lock": lock(("proptest", "1.12.0")),
        "fuzz/Cargo.lock": lock(("proptest", "1.4.0")),
    }).run("lint")
    assert (got.returncode, got.stdout) == (1, "")
    assert got.stderr == (
        f"{SLOW}  fuzz/Cargo.lock: proptest 1.4.0 is below 1.7.0\n{UPDATE}"
    )


@pytest.mark.parametrize("name", ["vendor/x/Cargo.lock", "crates/vendor/y/Cargo.lock"])
@pytest.mark.parametrize(("profile", "skip"), PROFILES)
def test_a_vendored_lock_is_not_read(
    name: str, profile: str, skip: str, tree: Planter
) -> None:
    """vendor/ is not the repository's, at the root or nested."""
    got = tree({name: lock(("proptest", "1.6.0"))}).run(profile)
    assert (got.returncode, got.stdout, got.stderr) == (0, skip, "")
    assert got.calls == NONE


@pytest.mark.parametrize(("profile", "skip"), PROFILES)
@pytest.mark.parametrize(
    "files",
    [
        {"Cargo.lock": lock(("rand", "0.9.0"))},
        {"Cargo.lock": lock()},
        {"README.md": "x\n"},
        {},
    ],
)
def test_no_proptest_locked_skips_clean_by_name(
    profile: str, skip: str, files: dict[str, str], tree: Planter
) -> None:
    """A lock without proptest or with no package, no lock, nothing tracked."""
    got = tree(files).run(profile)
    assert (got.returncode, got.stdout, got.stderr) == (0, skip, "")
    assert got.calls == NONE


@pytest.mark.parametrize(
    ("files", "why"),
    [
        ({"Cargo.lock": "[[package\n"}, "  Cargo.lock: "),
        ({"Cargo.lock": '[[package]]\nname = "proptest"\n'}, "proptest version"),
    ],
    ids=["not TOML", "no version"],
)
@pytest.mark.parametrize("profile", ["lint", "audit"])
def test_an_unreadable_lock_is_red_by_name(
    files: dict[str, str], why: str, profile: str, tree: Planter
) -> None:
    """A lock that will not decode is named, never read as empty."""
    got = tree(files).run(profile)
    assert (got.returncode, got.stdout) == (1, "")
    first, detail = got.stderr.splitlines()
    assert first == f"{rp.LABELS[profile]}: a tracked Cargo.lock could not be read:"
    assert detail.startswith("  Cargo.lock: ")
    assert why in detail
    assert got.calls == NONE


def test_a_tracked_lock_gone_from_disk_is_red(tree: Planter) -> None:
    """Tracked, then deleted: the read fails by name, never a skip."""
    planted_tree = tree(LOCKED)
    (planted_tree.root / "Cargo.lock").unlink()
    got = planted_tree.run("lint")
    assert got.returncode == 1, got.stderr
    assert got.stderr.startswith(
        "lint:rust-properties: a tracked Cargo.lock could not be read:\n"
        "  [Errno 2] No such file or directory: "
    )


def test_every_unreadable_lock_and_an_old_one_are_all_said(tree: Planter) -> None:
    """One unreadable lock hides neither another nor an old proptest."""
    got = tree({
        "a/Cargo.lock": "[[package\n",
        "b/Cargo.lock": '[[package]]\nname = "proptest"\n',
        "c/Cargo.lock": lock(("proptest", "1.6.0")),
    }).run("lint")
    assert got.returncode == 1
    lines = got.stderr.splitlines()
    assert lines[0] == "lint:rust-properties: a tracked Cargo.lock could not be read:"
    assert lines[1].startswith("  a/Cargo.lock: ")
    assert lines[2].startswith("  b/Cargo.lock: ")
    assert "proptest version" in lines[2]
    assert "\n".join(lines[3:]) + "\n" == (
        f"{SLOW}  c/Cargo.lock: proptest 1.6.0 is below 1.7.0\n{UPDATE}"
    )


SEED_LINE = re.compile(
    r"^audit:rust-properties: seed (\d+) \(reproduce: ORG_PROPERTY_SEED=(\d+)\)$",
    re.MULTILINE,
)


# audit:rust-properties: the repository's test task at a drawn seed.
def test_an_unset_seed_is_drawn_printed_and_handed_on(tree: Planter) -> None:
    """The printed seed is the one `mise run test` receives."""
    got = tree(LOCKED).run("audit")
    assert (got.returncode, got.stderr) == (0, "")
    found = SEED_LINE.fullmatch(got.stdout.rstrip("\n"))
    if found is None:
        pytest.fail(f"no seed line: {got.stdout}")
    assert typed_std.group(found, 1) == typed_std.group(found, 2)
    assert typed_std.group(found, 1) == got.seed
    assert int(typed_std.group(found, 1) or "") < 1 << rp.SEED_BITS
    assert got.calls == ["tasks ls --hidden --json", "run test"]
    assert got.cases == "unset"


def test_the_seed_line_is_flushed_before_the_test_task_runs(
    tree: Planter, flushed: Callable[[], support.Flushed]
) -> None:
    """The seed reaches the log ahead of anything the test task prints."""
    planted_tree = tree(LOCKED)
    out = flushed()
    got = planted_tree.run("audit", ORG_PROPERTY_SEED="9")
    assert got.returncode == 0
    want = "audit:rust-properties: seed 9 (reproduce: ORG_PROPERTY_SEED=9)\n"
    assert out.at[-1] == want


def test_two_unset_runs_draw_two_seeds(tree: Planter) -> None:
    """64 random bits: two draws that agree would be a fixed seed."""
    planted_tree = tree(LOCKED)
    seeds = {planted_tree.run("audit").seed for _ in range(DRAWS)}
    assert len(seeds) == DRAWS, seeds


@pytest.mark.parametrize("given", ["0", "7", "18446744073709551615"])
def test_a_given_seed_is_the_one_handed_on(given: str, tree: Planter) -> None:
    """ORG_PROPERTY_SEED=7 reruns seed 7; any u64 is a seed."""
    got = tree(LOCKED).run("audit", ORG_PROPERTY_SEED=given)
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == (
        f"audit:rust-properties: seed {given} (reproduce: ORG_PROPERTY_SEED={given})\n"
    )
    assert got.seed == given
    assert got.cases == "unset"


@pytest.mark.parametrize("given", ["notanumber", "-1", str(1 << 64)])
def test_a_seed_proptest_would_not_read_is_a_usage_error(
    given: str, tree: Planter
) -> None:
    """Proptest ignores a non-number without a word (measured)."""
    got = tree(LOCKED).run("audit", ORG_PROPERTY_SEED=given)
    assert (got.returncode, got.stdout) == (rp.EXIT_USAGE, "")
    assert got.stderr == (
        "audit:rust-properties: ORG_PROPERTY_SEED must be an integer from 0 to"
        f" 2^64-1, got '{given}'\n"
    )
    assert "run test" not in got.calls


@pytest.mark.parametrize("status", [0, 1, 101])
def test_the_test_task_status_is_the_task_status(status: int, tree: Planter) -> None:
    """A failing test task fails the audit and says where it lands."""
    got = tree(LOCKED).run("audit", STUB_EXIT=str(status), ORG_PROPERTY_SEED="9")
    assert got.returncode == status
    landed = (
        "audit:rust-properties: seed 9 — ORG_PROPERTY_SEED=9 mise run test"
        " reproduces it and\n"
        "  writes proptest's line into the *.proptest-regressions file beside"
        " the test;\n"
        "  commit that line with the fix, and every run, the gate's included,"
        " replays it first\n"
    )
    assert got.stderr == (landed if status else "")


NO_TEST = (
    " locks proptest, but the repository defines no test task —\n"
    "  nothing runs its properties; the gate's and this run's seed reach"
    " proptest through mise run test\n"
)


def test_no_test_task_is_red_by_lock_file(tree: Planter) -> None:
    """Proptest locked and nothing to run it: red, naming each lock once."""
    got = tree({
        "crates/b/Cargo.lock": lock(("proptest", "1.12.0")),
        "crates/a/Cargo.lock": lock(("proptest", "1.12.0"), ("proptest", "1.8.0")),
    }).run("audit", STUB_HAS_TEST="0")
    assert (got.returncode, got.stdout) == (1, "")
    assert got.stderr == (
        f"audit:rust-properties: crates/a/Cargo.lock crates/b/Cargo.lock{NO_TEST}"
    )
    assert got.calls == ["tasks ls --hidden --json"]


def test_no_test_task_and_a_bad_seed_are_both_said(tree: Planter) -> None:
    """Neither check reads the other's result: one run says both."""
    got = tree(LOCKED).run("audit", STUB_HAS_TEST="0", ORG_PROPERTY_SEED="-1")
    assert (got.returncode, got.stdout) == (rp.EXIT_USAGE, "")
    assert got.stderr == (
        f"audit:rust-properties: Cargo.lock{NO_TEST}"
        "audit:rust-properties: ORG_PROPERTY_SEED must be an integer from 0 to"
        " 2^64-1, got '-1'\n"
    )
    assert got.calls == ["tasks ls --hidden --json"]


def test_a_mise_that_cannot_list_is_red_by_its_words(tree: Planter) -> None:
    """A mise that cannot list tasks is red in its words, not "no test task"."""
    got = tree(LOCKED).run("audit", STUB_LS_FAILS="1")
    assert (got.returncode, got.stdout) == (1, "")
    assert got.stderr == (
        "audit:rust-properties: 'mise tasks ls --hidden --json' failed (exit 1):"
        " mise ERROR no config\n"
    )
    assert got.calls == ["tasks ls --hidden --json"]


def test_no_mise_is_red_by_the_readers_words(
    tree: Planter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No mise on PATH: the reader's words, never "no test task" (#2677)."""
    planted_tree = tree(LOCKED)
    monkeypatch.setenv("PATH", support.git_only(planted_tree.root.parent / "bare"))
    got = planted_tree.run("audit")
    assert got.returncode == 1
    assert got.stderr == (
        "audit:rust-properties: mise is not on PATH, so 'mise tasks ls --hidden"
        " --json' cannot say which tasks exist\n"
    )
    assert got.calls == NONE


def test_a_named_task_is_kept(tree: Planter) -> None:
    """MISE_TASK_NAME set by mise is the finding's task, not the label."""
    got = tree({"Cargo.lock": lock(("proptest", "1.0.0"))}).run(
        "lint", MISE_TASK_NAME="ci:lint"
    )
    assert got.stderr.startswith("ci:lint: proptest below 1.7.0")


# The task files: the one shell step, the skip with no Cargo.lock.
@pytest.mark.belt_child
@pytest.mark.parametrize("task", [LINT, AUDIT])
@pytest.mark.parametrize(
    "files",
    [{"README.md": "x\n"}, {"Cargo.lock": lock(("rand", "0.9.0"))}],
    ids=["no lock", "a lock"],
)
def test_the_task_file_skips_or_starts_the_belt(
    task: str,
    files: dict[str, str],
    tree: Planter,
    env: support.Env,
    task_run: support.TaskRunner,
) -> None:
    """No lock tracked: the file's own skip; else the belt's.

    The locks are the belt's selection (`belt selections cargo-locks`,
    #2295), so the belt starts either way.
    """
    root = tree(files).root
    python = support.tool("python3")
    as_mise = task_run(task)
    done = subprocess.run(
        as_mise.argv,
        cwd=root,
        env=env(ORG_PYTHON=python) | as_mise.env,
        capture_output=True,
        text=True,
    )
    skip = f"{task}: no tracked Cargo.lock locks proptest, skipped\n"
    assert (done.returncode, done.stdout, done.stderr) == (0, skip, "")


# The gate's seed is the belt's, and nothing in the gate moves it.
def test_the_belt_env_sets_the_seed_and_no_timeout() -> None:
    """mise/config.toml's two `[env]` lines, exactly as #1930 writes them."""
    env = decoded.as_object(CONFIG["env"], "env")
    assert (
        env.get("PROPTEST_RNG_SEED")
        == "{{ get_env(name='ORG_PROPERTY_SEED', default='1') }}"
    )
    assert env.get("PROPTEST_TIMEOUT") == "0"
    assert "PROPTEST_CASES" not in env


def test_the_gate_workflow_sets_no_property_seed() -> None:
    """ci.yml never sets ORG_PROPERTY_SEED, so the gate's seed is 1."""
    path = CANON / ".github" / "workflows" / "ci.yml"
    runs = "\n".join(r.text for r in workflow_yaml.runs(path))
    assert "ORG_PROPERTY_SEED" not in runs
    assert "ORG_PROPERTY_SEED" not in path.read_text()


# rust_properties.py's readings, in process.
@pytest.mark.parametrize(
    ("text", "said"),
    [
        ('package = "proptest"\n', "[[package]] is not a list"),
        (
            'package = [{ name = "rand", version = "0.9.0" }, 2]\n',
            "[[package]] 2 is not an object",
        ),
        ('[[package]]\nname = "proptest"\n', "proptest version is not a string"),
    ],
    ids=["not a list", "not a table", "no version"],
)
def test_a_lock_of_the_wrong_shape_is_refused_by_field(
    text: str, said: str, tmp_path: Path
) -> None:
    """The reader's refusal names the field, counting entries from 1."""
    path = tmp_path / "Cargo.lock"
    path.write_text(text)
    with pytest.raises(decoded.UndecodableError) as refused:
        rp.versions(path)
    assert str(refused.value) == said


def test_versions_against_the_minimum() -> None:
    """Below, at and above 1.7.0, and what is no version."""
    rows = [
        ("1.6.0", True),
        ("1.6.99", True),
        ("0.10.1", True),
        ("1.7.0-rc.1", True),
        ("not-a-version", True),
        ("1.7.0", False),
        ("1.7.0+build", False),
        ("1.12.0", False),
        ("2.0.0", False),
    ]
    for version, below in rows:
        assert below == rp.below_minimum(version)


def test_locks_proptest_reads_tracked_locks_only(tmp_path: Path) -> None:
    """audit_legs.py's answer: the lock files the tasks read."""
    (tmp_path / "vendor").mkdir()
    (tmp_path / "bad").mkdir()
    (tmp_path / "Cargo.lock").write_text(lock(("rand", "0.9.0")))
    vendored = lock(("proptest", "1.12.0"))
    (tmp_path / "vendor" / "Cargo.lock").write_text(vendored)
    (tmp_path / "bad" / "Cargo.lock").write_text("[[package\n")
    assert not rp.locks_proptest(tmp_path, ["Cargo.lock"])
    assert not rp.locks_proptest(tmp_path, ["Cargo.lock", "vendor/Cargo.lock"])
    assert rp.locks_proptest(tmp_path, ["bad/Cargo.lock"])
    assert rp.locks_proptest(tmp_path, ["gone/Cargo.lock"])


def test_the_help_says_what_the_command_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage with its two profiles, then the one line."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        rp.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt rust-properties [-h] {lint,audit}",
        "",
        "Hold proptest to the belt's seed",
    ]


def test_a_profile_that_is_neither_is_a_usage_error(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only lint and audit are profiles: 2, and nothing is read."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        rp.main(["fix"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (rp.EXIT_USAGE, "")
    assert err.splitlines()[-1] == (
        "belt rust-properties: error: argument profile: invalid choice: 'fix'"
        " (choose from 'lint', 'audit')"
    )
