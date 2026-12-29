"""Table tests for lint:fuzz-build: belt/fuzz_corpus.py, in process (#2191).

Each row plants a `fuzz/` crate in a git tree, stands in it, and calls
the command's `main`. `cargo` and `cargo-fuzz` are stubs (the canon
pins no Rust) on a PATH of the row's own: the stub answers `metadata`
with what the row plants and logs every call, which each row asserts,
so a row cannot pass by stopping somewhere else.

The harness is a member of the repository's one workspace (#2930): the
stub answers `metadata --no-deps` with the members a row plants, as
cargo 1.97.1 printed them for a root crate with a `fuzz` member.

The cargo texts are measured, never written by hand. The stale-lock
refusal was produced in a scratch crate whose version moved under its
lock, under cargo 1.82.0, 1.90.0 and 1.97.1: the first two print one
dialect, 1.97.1 the other, and both rows run. The unparsable manifest
and the broken lockfile are cargo 1.97.1's, from a root crate with a
`fuzz` member; `--no-deps` reads the first and never the second.

The corpus rows (#1889) plant a git repository, because the lint reads
the committed corpus through `git ls-files`: a target with no tracked
file under fuzz/corpus/<target>/ is red by name, an untracked corpus is
no corpus, and the tracked seeds are copied to a scratch directory and
replayed once each (`cargo fuzz run -s none <target> <scratch> --
-runs=0`). The stub logs the directory it was given and the seeds in it,
so a row proves the replay never reads the tree's own directory and
never sees an untracked file. A seed containing CRASH makes the stub
exit as libFuzzer does on a crashing input. A crashing seed's artifact
goes to the scratch directory too (`-artifact_prefix=`, after
cargo-fuzz's own, so it wins), never into fuzz/artifacts/. A failing
build or target listing ends the lint with cargo's status and nothing
after it runs. The stub also logs the release profile each call was
handed, which is the belt's and never the repository's (#3163). The
linker flags macOS adds (#3353) are read from `environment()` alone, the
platform patched, so each row runs on either. A tree
that tracks no fuzz/Cargo.toml is the skip (#2706). Each row ends the
command as the launcher does, so a refusal is its one finding.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, fuzz_corpus, launcher
from tests.support import shared as support
from tests.support.answering import Answer, answering

if TYPE_CHECKING:
    from tests.support import standins

# Stands in for cargo. `metadata --no-deps` prints the planted workspace
# and `metadata --locked` succeeds, unless a row plants a refusal of that
# one, whose text goes to stderr with status 101, as cargo does. `fuzz
# build` and `fuzz list` answer as a two-target crate would, unless
# PLANT_FAILS names one, which then exits 3 or 4.
# `fuzz run` logs the seeds in the directory it was given (relative, one
# line) and exits 77 with a libFuzzer-shaped report when one holds CRASH.
# Anything else is red, so a row that reaches for an unexpected command
# fails loudly.
CARGO_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${PLANT_LOG}"
{
  printf '%s' "$1 $2:"
  for name in "${!CARGO_PROFILE_RELEASE_@}"; do printf ' %s' "${name}=${!name}"; done
  printf '\\n'
} >> "${PLANT_PROFILES}"
case "$1 ${2:-}" in
  "metadata --no-deps")
    if [[ -f ${PLANT_UNREAD} ]]; then
      cat "${PLANT_UNREAD}" >&2
      exit 101
    fi
    cat "${PLANT_WORKSPACE}"
    ;;
  "metadata --locked")
    if [[ -f ${PLANT_REFUSAL} ]]; then
      cat "${PLANT_REFUSAL}" >&2
      exit 101
    fi
    echo '{}'
    ;;
  "fuzz build")
    [[ ${PLANT_FAILS} != build ]] || exit 3
    ;;
  "fuzz list")
    [[ ${PLANT_FAILS} != list ]] || exit 4
    printf 'parse\\nround_trip\\n'
    ;;
  "fuzz run")
    seeds=$(cd "$6" && find . -type f | LC_ALL=C sort | tr '\\n' ' ')
    printf 'seeds:%s\\n' "${seeds}" >> "${PLANT_LOG}"
    if grep -rqs CRASH "$6"; then
      echo "==1== ERROR: libFuzzer: deadly signal" >&2
      echo "SUMMARY: libFuzzer: deadly signal" >&2
      exit 77
    fi
    echo "INFO: seed corpus: files: 1"
    ;;
  *) exit 99 ;;
esac
"""
CARGO_FUZZ_STUB = "#!/usr/bin/env bash\nexit 99\n"

ASKED = "metadata --no-deps --format-version 1 --locked --manifest-path Cargo.toml"
PROBE = "metadata --locked --manifest-path Cargo.toml --format-version 1"
BUILT = [ASKED, PROBE, "fuzz build -s none", "fuzz list"]

MANIFEST = """\
[package]
name = "probe-fuzz"
version = "0.0.0"
publish = false
edition = "2024"

[package.metadata]
cargo-fuzz = true

[dependencies]
libfuzzer-sys = "0.4"

[[bin]]
name = "parse"
path = "fuzz_targets/parse.rs"

[[bin]]
name = "round_trip"
path = "fuzz_targets/round_trip.rs"
"""

# cargo 1.82.0 and 1.90.0, byte for byte but the path.
STALE_OLD = (
    "error: the lock file {lock} needs to be updated but --locked was "
    "passed to prevent this\n"
    "If you want to try to generate the lock file without accessing the "
    "network, remove the --locked flag and use --offline instead.\n"
)
# cargo 1.97.1, byte for byte but the path.
STALE_NEW = (
    "error: cannot update the lock file {lock} because --locked was passed "
    "to prevent this\n"
    "help: to generate the lock file without accessing the network, remove "
    "the --locked flag and use --offline instead.\n"
)
# cargo 1.97.1, byte for byte but the path.
BROKEN_LOCK = (
    "error: failed to parse lock file at: {lock}\n"
    "\n"
    "Caused by:\n"
    "  TOML parse error at line 15, column 9\n"
    "     |\n"
    "  15 | <<<<<<< x\n"
    "     |         ^\n"
    "  key with no value, expected `=`\n"
)
# cargo 1.97.1, byte for byte but the paths.
UNPARSABLE = (
    "error: unclosed table, expected `]`\n"
    " --> fuzz/Cargo.toml:7:11\n"
    "  |\n"
    "7 | [workspace\n"
    "  |           ^\n"
    "error: failed to load manifest for workspace member `{root}/fuzz`\n"
    "referenced by workspace at `{root}/Cargo.toml`\n"
)

STALE_HEAD = (
    "lint:fuzz-build: Cargo.lock is stale — it would be rewritten by the build\n"
)
STALE_REMEDY = "  fix with: cargo update --workspace\n"
SECOND_LOCK = (
    "lint:fuzz-build: fuzz/Cargo.lock is committed — one dependency graph has "
    "two lockfiles\n"
    "  the harness is a member of the repository's workspace, locked by "
    "Cargo.lock\n"
    "  fix with: git rm fuzz/Cargo.lock\n"
)
SECOND_WORKSPACE = (
    "lint:fuzz-build: fuzz/Cargo.toml declares a [workspace] table — the "
    "harness is a second workspace\n"
    "  the harness is a member of the repository's workspace: delete the "
    'table, and name "fuzz" in the [workspace] members of Cargo.toml\n'
)
NO_MEMBER = (
    "lint:fuzz-build: fuzz/Cargo.toml is not a member of the repository's "
    "workspace\n"
    '  name "fuzz" in the [workspace] members of Cargo.toml, and not in its '
    "exclude\n"
)
UNREAD = f"lint:fuzz-build: cargo {ASKED} exited {support.CARGO_FAILED}\n"
UNRESOLVED_HEAD = "lint:fuzz-build: the workspace does not resolve — cargo says:\n"
NO_CORPUS = (
    "lint:fuzz-build: fuzz target '{target}' has no committed corpus "
    "(no tracked file under fuzz/corpus/{target}/)\n"
)
NO_CORPUS_REMEDY = (
    "  commit seed inputs under fuzz/corpus/<target>/ — the gate replays "
    "them on every pull request\n"
    "  and make sure fuzz/.gitignore does not ignore corpus/\n"
)
CRASHED = (
    "lint:fuzz-build: fuzz target '{target}' fails on its committed corpus "
    "— libFuzzer says:\n"
)
# libFuzzer's own report, passed through after the finding (#1934).
LIBFUZZER_SAYS = (
    "==1== ERROR: libFuzzer: deadly signal\nSUMMARY: libFuzzer: deadly signal\n"
)
NO_CARGO_FUZZ = (
    "lint:fuzz-build: cargo-fuzz missing — the belt pins it lazy; install it by name:\n"
    "    MISE_ENV=rust,fuzz mise install cargo:cargo-fuzz\n"
)
NO_LOCK = (
    "lint:fuzz-build: Cargo.lock is not committed — an unlocked fuzz "
    "build is not deterministic\n"
)
UNCOPIED = "lint:fuzz-build: could not copy fuzz/corpus/parse/a out of the tree\n"
CRASHED_REMEDY = (
    "  every tracked file under fuzz/corpus/<target>/ is replayed once; "
    "fix the target or the seed\n"
)


# What a replay is given, before and after its target and directory.
RUN_HEAD: list[str] = ["fuzz", "run", "-s", "none"]
RUN_TAIL: list[str] = ["--", "-runs=0"]
ARTIFACT_FLAG = "-artifact_prefix="
# (target, the seeds its replay saw), per replay in order.
BOTH_SEEDED: list[tuple[str, str]] = [("parse", "./a "), ("round_trip", "./b ")]
NESTED_SEEDED: list[tuple[str, str]] = [
    ("parse", "./a "),
    ("round_trip", "./nested/b "),
]


class FuzzBuild:
    """lint:fuzz-build says "stale" only when cargo says the lock is."""

    def __init__(
        self,
        root: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        *,
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Plant a workspace with a fuzz member, its lock and the stubs; stand in it."""
        self.make_env = env
        self.capfd = capfd
        self.root = root / "repo"
        (self.root / "fuzz").mkdir(parents=True)
        (self.root / "Cargo.lock").write_text("")
        self.store = store
        self.stubs = root / "bin"
        for name, text in (("cargo", CARGO_STUB), ("cargo-fuzz", CARGO_FUZZ_STUB)):
            self.stub(name, text)
        self.log = self.stubs / "calls.log"
        self.profiles = self.stubs / "profiles.log"
        self.refusal = self.stubs / "refusal.txt"
        self.unread = self.stubs / "unread.txt"
        self.workspace = self.stubs / "workspace.json"
        self.members("Cargo.toml", "fuzz/Cargo.toml")
        for name, value in env().items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("PATH", f"{self.stubs}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("PLANT_LOG", str(self.log))
        monkeypatch.setenv("PLANT_PROFILES", str(self.profiles))
        monkeypatch.setenv("PLANT_REFUSAL", str(self.refusal))
        monkeypatch.setenv("PLANT_UNREAD", str(self.unread))
        monkeypatch.setenv("PLANT_WORKSPACE", str(self.workspace))
        monkeypatch.setenv("PLANT_FAILS", "")
        monkeypatch.setenv("MISE_TASK_NAME", "lint:fuzz-build")
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.chdir(self.root)
        self.git("init", "-q")
        self.git("add", "--", "Cargo.lock")

    def stub(self, name: str, text: str) -> None:
        """Plant an executable in the row's tool directory."""
        self.store.toolchain(self.stubs / name, text)

    def git(self, *args: str) -> None:
        """Run git in the planted tree, under the fixture environment."""
        subprocess.run(
            ["git", *args],
            cwd=self.root,
            env=self.make_env(),
            capture_output=True,
            check=True,
        )

    def seed(self, target: str, name: str, text: str, *, track: bool = True) -> None:
        """Write fuzz/corpus/<target>/<name>, and track it unless told not to."""
        path = self.root / "fuzz" / "corpus" / target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        if track:
            self.git("add", "--", str(path.relative_to(self.root)))

    def manifest(self, text: str) -> None:
        """Write fuzz/Cargo.toml and track it: the lint asks git (#2013)."""
        (self.root / "fuzz" / "Cargo.toml").write_text(text)
        self.git("add", "--", "fuzz/Cargo.toml")

    def members(self, *manifests: str) -> None:
        """Plant cargo's account of the root workspace, with these members."""
        packages = [
            {
                "id": f"path+file://{(self.root / manifest).parent}#0.0.0",
                "name": (self.root / manifest).parent.name,
                "version": "0.0.0",
                "manifest_path": str(self.root / manifest),
            }
            for manifest in manifests
        ]
        self.workspace.write_text(
            json.dumps({
                "packages": packages,
                "workspace_members": [package["id"] for package in packages],
                "workspace_root": str(self.root),
            })
        )

    def refuse(self, text: str) -> None:
        """Make the probe fail with cargo's `text` on stderr."""
        self.refusal.write_text(text)

    def run_lint(self) -> tuple[int, str, str, list[str]]:
        """Run the command in the planted crate.

        Returns:
            Exit status, stdout, stderr, and the cargo calls made.

        """
        if self.log.exists():
            self.log.unlink()
        self.capfd.readouterr()
        status = launcher.ended(lambda: fuzz_corpus.main([]))
        out, err = self.capfd.readouterr()
        calls = self.log.read_text().splitlines() if self.log.exists() else []
        return status, out, err, calls


@pytest.fixture
def fuzz_build(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    store: standins.Store,
) -> FuzzBuild:
    """Give each row its own FuzzBuild.

    Returns:
        The row's FuzzBuild.

    """
    root = tmp_path.resolve()
    return FuzzBuild(root, monkeypatch, capfd, env=env, store=store)


def replays(calls: list[str]) -> list[tuple[str, Path, str]]:
    """Split the calls after the build into (target, directory, seeds).

    Returns:
        One triple per `fuzz run`, in order.

    """
    assert calls[: len(BUILT)] == BUILT
    rest: list[str] = calls[len(BUILT) :]
    assert len(rest) % 2 == 0, rest
    runs: list[str] = rest[::2]
    listed: list[str] = rest[1::2]
    out: list[tuple[str, Path, str]] = []
    for run, seeds in zip(runs, listed, strict=True):
        words = run.split(" ")
        assert words[:4] == RUN_HEAD, run
        assert words[6:8] == RUN_TAIL, run
        assert len(words) == 9, run
        assert words[8].startswith(ARTIFACT_FLAG), run
        assert seeds.startswith("seeds:"), seeds
        out.append((words[4], Path(words[5]), seeds.removeprefix("seeds:")))
    return out


def seeded(calls: list[str]) -> list[tuple[str, str]]:
    """Return (target, seeds seen) per replay.

    Returns:
        The pairs, in replay order.

    """
    return [(target, seeds) for target, _, seeds in replays(calls)]


def test_a_member_harness_builds(fuzz_build: FuzzBuild) -> None:
    """A member with no lockfile of its own: built, replayed, all reported (#2930)."""
    fuzz_build.seed("parse", "a", "x")
    fuzz_build.seed("round_trip", "b", "y")
    fuzz_build.manifest(MANIFEST)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, err) == (0, "")
    assert out == (
        "lint:fuzz-build: 2 target(s) build, lockfile current, "
        "2 committed seed(s) replay clean\n"
    )
    assert seeded(calls) == BOTH_SEEDED


def test_a_fuzz_build_takes_cargo_s_release_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every key at cargo's default, over the caller's; the rest is the caller's."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("CARGO_PROFILE_RELEASE_LTO", "fat")
    monkeypatch.setenv("PLANTED", "kept")
    assert fuzz_corpus.environment() == os.environ | {
        "CARGO_PROFILE_RELEASE_OPT_LEVEL": "3",
        "CARGO_PROFILE_RELEASE_DEBUG": "false",
        "CARGO_PROFILE_RELEASE_STRIP": "none",
        "CARGO_PROFILE_RELEASE_DEBUG_ASSERTIONS": "false",
        "CARGO_PROFILE_RELEASE_OVERFLOW_CHECKS": "false",
        "CARGO_PROFILE_RELEASE_LTO": "false",
        "CARGO_PROFILE_RELEASE_PANIC": "unwind",
        "CARGO_PROFILE_RELEASE_INCREMENTAL": "false",
        "CARGO_PROFILE_RELEASE_CODEGEN_UNITS": "16",
        "CARGO_PROFILE_RELEASE_RPATH": "false",
    }


@pytest.mark.parametrize(
    ("had", "kept"),
    [
        pytest.param(None, [], id="unset"),
        pytest.param("", [], id="empty"),
        pytest.param("-Dwarnings --cfg x", ["-Dwarnings", "--cfg", "x"], id="set"),
    ],
)
def test_macos_names_each_coverage_hook_to_the_linker(
    monkeypatch: pytest.MonkeyPatch, had: str | None, kept: list[str]
) -> None:
    """Fifteen flags, one per hook, after the caller's own (#3353)."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("RUSTFLAGS", raising=False)
    if had is not None:
        monkeypatch.setenv("RUSTFLAGS", had)
    assert fuzz_corpus.environment()["RUSTFLAGS"].split(" ") == [
        *kept,
        "-Clink-arg=-Wl,-U,___sanitizer_cov_8bit_counters_init",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_pcs_init",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_trace_pc_indir",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_trace_switch",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_trace_cmp1",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_trace_cmp2",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_trace_cmp4",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_trace_cmp8",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_trace_const_cmp1",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_trace_const_cmp2",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_trace_const_cmp4",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_trace_const_cmp8",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_trace_div4",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_trace_div8",
        "-Clink-arg=-Wl,-U,___sanitizer_cov_trace_gep",
    ]


@pytest.mark.parametrize("had", [None, "", "-Dwarnings --cfg x"])
def test_other_platforms_leave_rustflags_alone(
    monkeypatch: pytest.MonkeyPatch, had: str | None
) -> None:
    """GNU's linker needs no names: unset stays unset, a value stays as it is."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("RUSTFLAGS", raising=False)
    if had is not None:
        monkeypatch.setenv("RUSTFLAGS", had)
    assert fuzz_corpus.environment().get("RUSTFLAGS") == had


def test_the_build_and_each_replay_take_the_belt_s_profile(
    fuzz_build: FuzzBuild, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller's fat LTO reaches neither the build nor a replay (#3163)."""
    monkeypatch.setenv("CARGO_PROFILE_RELEASE_LTO", "fat")
    fuzz_build.manifest(MANIFEST)
    fuzz_build.seed("parse", "a", "x")
    fuzz_build.seed("round_trip", "b", "y")
    status, _, err, _ = fuzz_build.run_lint()
    assert (status, err) == (0, "")
    profile = " ".join(f"{k}={v}" for k, v in sorted(fuzz_corpus.RELEASE.items()))
    built = [
        line
        for line in fuzz_build.profiles.read_text().splitlines()
        if line.startswith(("fuzz build:", "fuzz run:"))
    ]
    assert built == [
        f"fuzz build: {profile}",
        f"fuzz run: {profile}",
        f"fuzz run: {profile}",
    ]


def test_a_target_with_no_tracked_corpus_is_red(fuzz_build: FuzzBuild) -> None:
    """No tracked file under fuzz/corpus/<target>/ reds, naming it."""
    fuzz_build.manifest(MANIFEST)
    fuzz_build.seed("parse", "a", "x")
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out) == (1, "")
    assert err == NO_CORPUS.format(target="round_trip") + NO_CORPUS_REMEDY
    assert calls == BUILT


def test_every_target_with_no_corpus_is_one_refusal_each(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> None:
    """`seeded` raises one refusal per bare target, in the listing's order."""
    tree = tmp_path / "tree"
    seed = tree / "fuzz/corpus/parse/a"
    seed.parent.mkdir(parents=True)
    seed.write_text("x")
    track(tree)
    monkeypatch.chdir(tree)
    with pytest.RaisesGroup(
        pytest.RaisesExc(findings.RefusedError, match=r"^fuzz target 'one' has no "),
        pytest.RaisesExc(findings.RefusedError, match=r"^fuzz target 'two' has no "),
        match=r"^fuzz targets with no committed corpus$",
    ):
        fuzz_corpus.seeded(["one", "parse", "two"], tmp_path / "scratch")


def test_an_untracked_corpus_is_no_corpus(fuzz_build: FuzzBuild) -> None:
    """A corpus on disk that git does not track is red: tracked files only."""
    fuzz_build.manifest(MANIFEST)
    fuzz_build.seed("parse", "a", "x")
    fuzz_build.seed("round_trip", "b", "y", track=False)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out) == (1, "")
    assert err == NO_CORPUS.format(target="round_trip") + NO_CORPUS_REMEDY
    assert calls == BUILT


def test_one_tracked_seed_per_target_passes(fuzz_build: FuzzBuild) -> None:
    """One seed is a corpus; an untracked sibling is never replayed."""
    fuzz_build.manifest(MANIFEST)
    fuzz_build.seed("parse", "a", "x")
    fuzz_build.seed("parse", "local-find", "CRASH", track=False)
    fuzz_build.seed("round_trip", "nested/b", "y")
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, err) == (0, "")
    assert out == (
        "lint:fuzz-build: 2 target(s) build, lockfile current, "
        "2 committed seed(s) replay clean\n"
    )
    assert seeded(calls) == NESTED_SEEDED


def test_a_crashing_seed_is_red(fuzz_build: FuzzBuild) -> None:
    """A tracked seed the target fails on reds, naming the target."""
    fuzz_build.manifest(MANIFEST)
    fuzz_build.seed("parse", "a", "CRASH")
    fuzz_build.seed("round_trip", "b", "y")
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out) == (1, "")
    assert err == CRASHED.format(target="parse") + CRASHED_REMEDY + LIBFUZZER_SAYS
    assert seeded(calls) == BOTH_SEEDED


def test_the_replay_reads_a_directory_outside_the_tree(fuzz_build: FuzzBuild) -> None:
    """The replay never gets fuzz/corpus, and its scratch copy is removed."""
    fuzz_build.manifest(MANIFEST)
    fuzz_build.seed("parse", "a", "x")
    fuzz_build.seed("round_trip", "b", "y")
    status, _, err, calls = fuzz_build.run_lint()
    assert (status, err) == (0, "")
    replayed = replays(calls)
    assert len(replayed) == 2
    for line in calls:
        assert "fuzz/corpus" not in line
    for _, directory, _ in replayed:
        assert directory.is_absolute(), directory
        assert not directory.resolve().is_relative_to(fuzz_build.root), directory
        assert not directory.exists(), directory


@pytest.mark.parametrize("dialect", [STALE_OLD, STALE_NEW])
def test_a_stale_lock_is_called_stale(fuzz_build: FuzzBuild, dialect: str) -> None:
    """Only cargo's lockfile refusal earns the stale message."""
    lock = f"{fuzz_build.root}/Cargo.lock"
    fuzz_build.manifest(MANIFEST)
    text = dialect.format(lock=lock)
    fuzz_build.refuse(text)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out) == (1, "")
    assert err == STALE_HEAD + STALE_REMEDY + text
    assert calls == [ASKED, PROBE]


def test_a_second_lockfile_is_red(fuzz_build: FuzzBuild) -> None:
    """A tracked fuzz/Cargo.lock locks the one graph twice (#2930)."""
    fuzz_build.manifest(MANIFEST)
    (fuzz_build.root / "fuzz" / "Cargo.lock").write_text("")
    fuzz_build.git("add", "--", "fuzz/Cargo.lock")
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out, err) == (1, "", SECOND_LOCK)
    assert calls == []


@pytest.mark.parametrize(
    "table",
    [
        "[workspace]\n",
        '[workspace]\nmembers = ["."]\n',
        "[workspace.metadata]\nx = 1\n",
    ],
)
def test_a_workspace_table_is_red(fuzz_build: FuzzBuild, table: str) -> None:
    """A harness that is its own workspace root is a second workspace (#2930)."""
    fuzz_build.manifest(MANIFEST + "\n" + table)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out, err) == (1, "", SECOND_WORKSPACE)
    assert calls == []


def test_a_harness_outside_the_workspace_is_red(fuzz_build: FuzzBuild) -> None:
    """Unlisted or excluded: red before the probe, which would say stale."""
    fuzz_build.manifest(MANIFEST)
    fuzz_build.members("Cargo.toml")
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out, err) == (1, "", NO_MEMBER)
    assert calls == [ASKED]


def test_another_probe_failure_passes_cargo_through(fuzz_build: FuzzBuild) -> None:
    """Cargo's own error, with no lockfile remedy that cannot help."""
    fuzz_build.manifest(MANIFEST)
    text = BROKEN_LOCK.format(lock=f"{fuzz_build.root}/Cargo.lock")
    fuzz_build.refuse(text)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out) == (1, "")
    assert err == UNRESOLVED_HEAD + text
    assert calls == [ASKED, PROBE]


def test_an_unparsable_manifest_is_left_to_cargo(fuzz_build: FuzzBuild) -> None:
    """The table check never claims a parse error as a workspace table."""
    fuzz_build.manifest(MANIFEST + "[workspace\n")
    text = UNPARSABLE.format(root=fuzz_build.root)
    fuzz_build.unread.write_text(text)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out) == (support.CARGO_FAILED, "")
    assert err == text + UNREAD
    assert calls == [ASKED]


def test_a_crash_artifact_lands_in_the_scratch_directory(fuzz_build: FuzzBuild) -> None:
    """LibFuzzer's -artifact_prefix names the scratch copy, never the tree."""
    fuzz_build.manifest(MANIFEST)
    fuzz_build.seed("parse", "a", "CRASH")
    fuzz_build.seed("round_trip", "b", "y")
    status, _, _, calls = fuzz_build.run_lint()
    assert status == 1
    replayed = replays(calls)
    assert len(replayed) == 2
    for line, (_, directory, _) in zip(
        [c for c in calls if c.startswith("fuzz run ")], replayed, strict=True
    ):
        prefix = Path(line.split(" ")[8].removeprefix(ARTIFACT_FLAG))
        assert line.endswith("/"), line
        assert prefix == directory.parent
        assert not prefix.resolve().is_relative_to(fuzz_build.root), line
        assert "fuzz/artifacts" not in line


def test_cargo_fuzz_missing_is_red(
    fuzz_build: FuzzBuild, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No cargo-fuzz on PATH reds with the pin remedy, before any cargo call."""
    fuzz_build.manifest(MANIFEST)
    (fuzz_build.stubs / "cargo-fuzz").unlink()
    # git stays: the command asks it whether fuzz/ is tracked first.
    monkeypatch.setenv("PATH", support.git_only(fuzz_build.stubs))
    status, out, err, calls = fuzz_build.run_lint()
    said = f"{NO_CARGO_FUZZ}  {support.lacks('fuzz')}\n"
    assert (status, out, err) == (1, "", said)
    assert calls == []


def test_an_untracked_lock_is_red(fuzz_build: FuzzBuild) -> None:
    """A lockfile on disk that git does not track is no lockfile."""
    fuzz_build.manifest(MANIFEST)
    fuzz_build.git("rm", "-q", "--cached", "--", "Cargo.lock")
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out, err) == (1, "", NO_LOCK)
    assert calls == []


@pytest.mark.parametrize(
    ("step", "call", "code"),
    [("build", "fuzz build -s none", 3), ("list", "fuzz list", 4)],
)
def test_a_failed_build_or_listing_ends_with_cargo_status(
    fuzz_build: FuzzBuild,
    monkeypatch: pytest.MonkeyPatch,
    *,
    step: str,
    call: str,
    code: int,
) -> None:
    """Cargo's own status and words; nothing after the failed step runs."""
    fuzz_build.manifest(MANIFEST)
    fuzz_build.seed("parse", "a", "x")
    fuzz_build.seed("round_trip", "b", "y")
    monkeypatch.setenv("PLANT_FAILS", step)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out, err) == (code, "", "")
    assert calls == BUILT[: BUILT.index(call) + 1]


def test_a_seed_that_cannot_be_copied_is_red(fuzz_build: FuzzBuild) -> None:
    """A tracked seed missing from disk: the copy names it and nothing replays."""
    fuzz_build.manifest(MANIFEST)
    fuzz_build.seed("parse", "a", "x")
    fuzz_build.seed("round_trip", "b", "y")
    (fuzz_build.root / "fuzz" / "corpus" / "parse" / "a").unlink()
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out, err) == (1, "", UNCOPIED)
    assert calls == BUILT


def test_two_seeds_of_one_target_are_both_replayed(fuzz_build: FuzzBuild) -> None:
    """A target's second seed lands beside its first in the scratch copy."""
    fuzz_build.manifest(MANIFEST)
    fuzz_build.seed("parse", "a", "x")
    fuzz_build.seed("parse", "b", "x")
    fuzz_build.seed("round_trip", "c", "y")
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, err) == (0, "")
    assert out == (
        "lint:fuzz-build: 2 target(s) build, lockfile current, "
        "3 committed seed(s) replay clean\n"
    )
    assert seeded(calls) == [("parse", "./a ./b "), ("round_trip", "./c ")]


def test_a_corpus_git_cannot_list_is_refused(
    fuzz_build: FuzzBuild, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No git to start: the copy refuses, naming the corpus, and writes nothing."""
    monkeypatch.setenv("PATH", str(fuzz_build.stubs))
    fuzz_build.capfd.readouterr()
    with pytest.raises(findings.RefusedError) as refused:
        fuzz_corpus.copy("parse", fuzz_build.root / "base")
    said = refused.value
    assert (str(said), said.subject, said.detail, said.status) == (
        "git could not list the tracked fuzz/corpus/parse/",
        "",
        (),
        1,
    )
    assert fuzz_build.capfd.readouterr() == ("", "")


def test_a_tree_with_no_fuzz_crate_is_skipped(fuzz_build: FuzzBuild) -> None:
    """No fuzz/Cargo.toml tracked: the task's skip line, and no cargo call."""
    (fuzz_build.root / "fuzz" / "Cargo.toml").write_text(MANIFEST)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out, err) == (0, "lint:fuzz-build: no fuzz/, skipped\n", "")
    assert calls == []


@pytest.mark.parametrize(
    ("text", "printed"),
    [
        pytest.param("a  \n\n", "a  \n", id="blanks before the newline are kept"),
        pytest.param("SIGFPE in DIV_MAX", "SIGFPE in DIV_MAX\n", id="a last X kept"),
    ],
)
def test_a_tool_s_words_end_on_one_newline(
    capfd: pytest.CaptureFixture[str], text: str, printed: str
) -> None:
    """Only trailing newlines are dropped, then one is written."""
    fuzz_corpus.said(text)
    assert capfd.readouterr() == ("", printed)


def test_a_git_that_cannot_answer_is_red_not_skipped(fuzz_build: FuzzBuild) -> None:
    """Git exiting 128: its words are the one finding, never the skip (#2013)."""
    fuzz_build.manifest(MANIFEST)
    fuzz_build.stub("git", "#!/bin/sh\necho 'git: planted failure' >&2\nexit 128\n")
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out, err, calls) == (
        1,
        "",
        (
            "lint:fuzz-build: git could not say whether fuzz/Cargo.toml is"
            " tracked (exit 128): git: planted failure\n"
        ),
        [],
    )


def test_a_tool_s_words_that_are_no_utf_8_are_shown() -> None:
    """A failed probe's and a failed replay's: the byte's escape (#3664)."""
    task = {"MISE_TASK_NAME": "lint:fuzz-build", "ORG_FINDINGS": ""}
    with answering(lambda _: Answer(101, err=b"a\xff\n"), **task) as tools:
        assert not fuzz_corpus.locked()
    assert tools.err == f"{UNRESOLVED_HEAD}a\\xff\n"
    with answering(lambda _: Answer(77, b"b\xff\n"), **task) as tools:
        assert not fuzz_corpus.replayed(["parse"], Path("scratch"))
    assert tools.err == f"{CRASHED.format(target='parse')}{CRASHED_REMEDY}b\\xff\n"


def test_a_target_listing_that_is_no_utf_8_is_refused(
    fuzz_build: FuzzBuild, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lint reads its targets from it, so nothing is replayed (#3664)."""
    fuzz_build.manifest(MANIFEST)
    monkeypatch.setattr(fuzz_corpus, "guard", lambda: None)
    with (
        answering(lambda _: Answer(out=b"\xff\n"), real=["git"]) as tools,
        pytest.raises(decoded.UndecodableError) as refused,
    ):
        fuzz_corpus.main([])
    assert str(refused.value) == "not UTF-8: byte 0 cannot be decoded"
    assert tools.calls[-1].argv == ["cargo", "fuzz", "list"]


def test_a_fuzz_manifest_that_is_not_there_roots_no_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As one TOML refuses: cargo is started, and says so itself (#3712)."""
    monkeypatch.chdir(tmp_path)
    assert not fuzz_corpus.rooted()
