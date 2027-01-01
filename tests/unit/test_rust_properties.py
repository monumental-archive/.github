"""Table tests for the Rust property tasks and the belt's seed (#1930).

`belt rust-properties` is called in process, from a planted git tree.
`mise` is a STUB on PATH, a child as the real one is: the audit runs
the repository's own `test` task and the belt's `test:pgrx` through it,
and the stub records each call, and for each task the ORG_PROPERTY_SEED
it was handed and whether a PROPTEST_CASES reached it. A refusal is
raised (#2706), and the rows end the call as the launcher does. The skip
where no Cargo.lock is tracked is the command's, its task file one
command. What proptest does with the seed the belt's `[env]` hands it
was measured on real crates and is recorded in docs/tooling-verdicts.md;
the rows that hold the two `[env]` lines to exactly what was measured are
tests/repo/test_rust_properties.py's.

Each red row asserts its message, not just the exit status: a planted
row scored on exit alone can pass for the wrong reason.
"""

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher, typed_std
from belt import rust_properties as rp
from belt.skipped import Skip
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

# Two unset runs, each drawing its own seed.
DRAWS = 2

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

# The repository's mise: records each call and what each `run` was handed,
# a line a task, lists a `test` task to `tasks ls` with STUB_HAS_TEST (or
# cannot list with STUB_LS_FAILS), and exits STUB_EXIT from `run test` and
# STUB_PGRX_EXIT from `run test:pgrx`.
STUB = """\
#!/usr/bin/env bash
out="${STUB_OUT:?}"
echo "$*" >> "${out}/calls"
if [[ $* == "tasks ls --hidden --json" ]]; then
  [[ -z ${STUB_LS_FAILS:-} ]] || { echo "mise ERROR no config" >&2; exit 1; }
  if [[ ${STUB_HAS_TEST:-1} == 1 ]]; then echo '[{"name": "test"}]'; else echo '[]'; fi
  exit
fi
echo "${ORG_PROPERTY_SEED-unset}" >> "${out}/seeds"
echo "${PROPTEST_CASES-unset}" >> "${out}/cases"
echo "${GIT_DIR-unset} ${GIT_INDEX_FILE-unset}" >> "${out}/git"
[[ $* == "run test" ]] || exit "${STUB_PGRX_EXIT:-0}"
exit "${STUB_EXIT:-0}"
"""


@dataclass(frozen=True)
class Ran:
    """A finished command: exit status, output, and what the stub saw."""

    returncode: int
    stdout: str
    stderr: str
    calls: list[str]
    seeds: list[str]
    cases: list[str]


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
        code = launcher.ended(lambda: rp.main([profile]))
        said = self.capfd.readouterr()
        calls, seeds, cases = (
            path.read_text().splitlines() if path.exists() else []
            for path in (self.out / n for n in ("calls", "seeds", "cases"))
        )
        return Ran(
            returncode=code,
            stdout=said.out,
            stderr=said.err,
            calls=calls,
            seeds=seeds,
            cases=cases,
        )


# Plants a tracked tree of the files given, the stub mise on PATH.
Planter = Callable[[dict[str, str]], Tree]


@pytest.fixture
def tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
    store: standins.Store,
) -> Planter:
    """Give a row the planter of a tracked tree.

    Returns:
        The planter.

    """

    def plant(files: dict[str, str]) -> Tree:
        root, out, stubs = tmp_path / "repo", tmp_path / "out", tmp_path / "bin"
        for d in (root, out):
            d.mkdir()
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        track(root)
        store.plant(stubs / "mise", STUB)
        monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("STUB_OUT", str(out))
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.delenv("ORG_PROPERTY_SEED", raising=False)
        monkeypatch.delenv("PROPTEST_CASES", raising=False)
        return Tree(root, out, monkeypatch, capfd)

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


@pytest.mark.parametrize(
    "name",
    ["vendor/x/Cargo.lock", "crates/vendor/y/Cargo.lock", "crates/vendor/Cargo.lock"],
)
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


# What the audit starts where a lock holds proptest and a `test` task is there.
BOTH = ["tasks ls --hidden --json", "run test", "run test:pgrx"]


# audit:rust-properties: what the gate's test leg runs, at a drawn seed.
def test_an_unset_seed_is_drawn_printed_and_handed_on(tree: Planter) -> None:
    """The printed seed is the one both tasks receive, `test` first (#3958)."""
    got = tree(LOCKED).run("audit")
    assert (got.returncode, got.stderr) == (0, "")
    found = SEED_LINE.fullmatch(got.stdout.rstrip("\n"))
    if found is None:
        pytest.fail(f"no seed line: {got.stdout}")
    assert typed_std.group(found, 1) == typed_std.group(found, 2)
    assert got.seeds == [typed_std.group(found, 1)] * 2
    assert int(typed_std.group(found, 1) or "") < rp.SEED_BOUND
    assert got.calls == BOTH
    assert got.cases == ["unset"] * 2


def test_each_task_is_given_none_of_git_s_variables(tree: Planter) -> None:
    """It asks git about the repository, and sets them for its tests (#3943)."""
    planted = tree(LOCKED)
    assert planted.run("audit").returncode == 0
    assert (planted.out / "git").read_text() == "unset unset\n" * 2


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
    planted_tree.run("audit")
    got = planted_tree.run("audit")
    assert len(set(got.seeds)) == DRAWS, got.seeds


@pytest.mark.parametrize("given", ["0", "7", "18446744073709551615"])
def test_a_given_seed_is_the_one_handed_on(given: str, tree: Planter) -> None:
    """ORG_PROPERTY_SEED=7 reruns seed 7; any u64 is a seed."""
    got = tree(LOCKED).run("audit", ORG_PROPERTY_SEED=given)
    assert (got.returncode, got.stderr) == (0, "")
    assert got.stdout == (
        f"audit:rust-properties: seed {given} (reproduce: ORG_PROPERTY_SEED={given})\n"
    )
    assert got.seeds == [given] * 2
    assert got.cases == ["unset"] * 2


@pytest.mark.parametrize("given", ["notanumber", "-1", str(1 << 64), "9" * 5000])
def test_a_seed_proptest_would_not_read_is_a_usage_error(
    given: str, tree: Planter
) -> None:
    """Proptest ignores a non-number without a word (measured)."""
    got = tree(LOCKED).run("audit", ORG_PROPERTY_SEED=given)
    assert (got.returncode, got.stdout) == (2, "")
    assert got.stderr == (
        "audit:rust-properties: ORG_PROPERTY_SEED must be an integer from 0 to"
        f" 18446744073709551615, got '{given}'\n"
    )
    assert got.calls == []


# What the audit says of each red task at seed 9.
RED_TEST = (
    "audit:rust-properties: mise run test failed at seed 9:"
    " ORG_PROPERTY_SEED=9 mise run test reproduces it\n"
    "  that run writes proptest's line into <file>.proptest-regressions beside a\n"
    "  test under tests/, or proptest-regressions/<the test's path under src>.txt at\n"
    "  the crate's root for one under src/; commit that line with the fix: it is a\n"
    "  seed, and every `test` run, the gate's included, replays it first while the\n"
    "  test keeps its path and its strategy; an input that has to keep holding is a\n"
    "  test of its own\n"
)
RED_PGRX = (
    "audit:rust-properties: mise run test:pgrx failed at seed 9:"
    " ORG_PROPERTY_SEED=9 mise run test:pgrx reproduces it\n"
    "  pgrx's runner keeps no line of a property's failing input, so the log alone\n"
    "  has it; an input that has to keep holding is a test of its own\n"
)


@pytest.mark.parametrize(
    ("test", "pgrx", "status", "said"),
    [
        (0, 0, 0, ""),
        (1, 0, 1, RED_TEST),
        (101, 0, 101, RED_TEST),
        (0, 1, 1, RED_PGRX),
        (0, 101, 101, RED_PGRX),
        (101, 3, 101, RED_TEST + RED_PGRX),
    ],
)
def test_each_red_task_is_named_and_reds_the_audit(
    test: int, pgrx: int, status: int, said: str, tree: Planter
) -> None:
    """Both run whatever the first ended with; the first red one's status."""
    got = tree(LOCKED).run(
        "audit",
        STUB_EXIT=str(test),
        STUB_PGRX_EXIT=str(pgrx),
        ORG_PROPERTY_SEED="9",
    )
    assert (got.returncode, got.stderr) == (status, said)
    assert (got.calls, got.seeds) == (BOTH, ["9", "9"])


NO_TEST = (
    " locks proptest, but the repository defines no test task —\n"
    "  nothing runs a property outside a pgrx extension; the gate's and this"
    " run's seed reach one through mise run test\n"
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


def test_a_bad_seed_is_said_alone_where_no_test_task_is(tree: Planter) -> None:
    """The seed is read before mise is asked for the tasks (#3774)."""
    got = tree(LOCKED).run("audit", STUB_HAS_TEST="0", ORG_PROPERTY_SEED="-1")
    assert (got.returncode, got.stdout) == (2, "")
    assert got.stderr == (
        "audit:rust-properties: ORG_PROPERTY_SEED must be an integer from 0 to"
        " 18446744073709551615, got '-1'\n"
    )
    assert got.calls == []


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


def test_a_proptest_below_1_7_raises_the_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The lint raises it, for the launcher to write: each pin, the remedy."""
    monkeypatch.setenv("MISE_TASK_NAME", "lint:rust-properties")
    with pytest.raises(findings.RefusedError) as refused:
        rp.lint("lint:rust-properties", [("a/Cargo.lock", "1.6.0")])
    got = refused.value
    assert (str(got), got.detail, got.subject, got.status) == (
        (
            "proptest below 1.7.0 ignores PROPTEST_RNG_SEED,"
            " so the gate's seed never reaches it:"
        ),
        (
            "a/Cargo.lock: proptest 1.6.0 is below 1.7.0",
            "update proptest to 1.7.0 or later (cargo update -p proptest)",
        ),
        "",
        1,
    )


def test_a_named_task_is_kept(tree: Planter) -> None:
    """MISE_TASK_NAME set by mise is the finding's task, not the label."""
    got = tree({"Cargo.lock": lock(("proptest", "1.0.0"))}).run(
        "lint", MISE_TASK_NAME="ci:lint"
    )
    assert got.stderr.startswith("ci:lint: proptest below 1.7.0")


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
        ("1.8.0\n", True),
        ("\u0661.8.0", True),
        (f"1.{'9' * 5000}.0", True),
        ("1.7.0", False),
        ("1.7.0+build", False),
        ("1.12.0", False),
        ("2.0.0", False),
    ]
    for version, below in rows:
        assert below == rp.below_minimum(version)


def test_the_proptests_or_the_skip(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2885): tracked, unvendored locks; an unreadable one is work."""
    monkeypatch.chdir(tmp_path)
    vendored = tmp_path / "crates" / "vendor" / "y" / "Cargo.lock"
    vendored.parent.mkdir(parents=True)
    vendored.write_text(lock(("proptest", "1.12.0")))
    (tmp_path / "Cargo.lock").write_text(lock(("rand", "0.9.0")))
    track(tmp_path)
    assert rp.proptests() == Skip("no tracked Cargo.lock locks proptest")
    (tmp_path / "Cargo.lock").write_text(lock(("proptest", "1.12.0")))
    pins = [("Cargo.lock", "1.12.0")]
    assert rp.proptests() == (pins, [])
    (tmp_path / "Cargo.lock").write_text("[[package\n")
    found = rp.proptests()
    assert not isinstance(found, Skip)
    assert found[0] == []
    assert [line.partition(": ")[0] for line in found[1]] == ["Cargo.lock"]


def test_a_profile_that_is_neither_is_a_usage_error(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only lint and audit are profiles: 2, and nothing is read."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        rp.main(["fix"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (support.USAGE, "")
    assert err.splitlines()[-1] == (
        "belt rust-properties: error: argument profile: invalid choice: 'fix'"
        " (choose from 'lint', 'audit')"
    )
