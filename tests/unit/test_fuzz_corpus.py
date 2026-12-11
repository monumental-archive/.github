"""Table tests for lint:fuzz-build: belt/fuzz_corpus.py, in process (#2191).

Each row plants a `fuzz/` crate in a git tree, stands in it, and calls
the command's `main`. `cargo` and `cargo-fuzz` are stubs (the canon
pins no Rust) on a PATH of the row's own: the stub answers `metadata`
with what the row plants and logs every call, which each row asserts,
so a row cannot pass by stopping somewhere else.

The cargo texts are measured, never written by hand. The stale-lock
refusal was produced in a scratch crate whose parent version moved
under its fuzz lock, under cargo 1.82.0, 1.90.0 and 1.97.1: the first
two print one dialect, 1.97.1 the other, and both rows run. The
resolution failure is the one #1290 reported, reproduced by nesting a
crate with no `[workspace]` table under another workspace (cargo
1.97.1). cargo-fuzz 0.13.2's `init` was measured too: it writes no
`[workspace]` table, so the remedy printed is the empty table cargo's
own error recommends, which edtf and release-lab carry.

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
after it runs. A tree that tracks no fuzz/Cargo.toml is the skip
(#2706). Each row ends the command as the launcher does, so a refusal
is its one finding.
"""

import os
import subprocess
from pathlib import Path

import pytest

from belt import findings, fuzz_corpus, launcher
from tests import support

# Stands in for cargo. `metadata` succeeds when no refusal is planted and
# otherwise prints the planted text on stderr and exits 101, as cargo
# does; `fuzz build` and `fuzz list` answer as a two-target crate would,
# unless PLANT_FAILS names one, which then exits 3 or 4.
# `fuzz run` logs the seeds in the directory it was given (relative, one
# line) and exits 77 with a libFuzzer-shaped report when one holds CRASH.
# Anything else is red, so a row that reaches for an unexpected command
# fails loudly.
CARGO_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${PLANT_LOG}"
case "$1 ${2:-}" in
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

PROBE = "metadata --locked --manifest-path fuzz/Cargo.toml --format-version 1"
BUILT = [PROBE, "fuzz build -s none", "fuzz list"]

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
WORKSPACE = "\n[workspace]\n"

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
# cargo 1.97.1 in a nested worktree, byte for byte but the paths.
NESTED = (
    "error: current package believes it's in a workspace when it's not:\n"
    "current:   {root}/fuzz/Cargo.toml\n"
    "workspace: /outer/Cargo.toml\n"
    "\n"
    "this may be fixable by adding `inner/fuzz` to the `workspace.members` "
    "array of the manifest located at: /outer/Cargo.toml\n"
    "Alternatively, to keep it out of the workspace, add the package to the "
    "`workspace.exclude` array, or add an empty `[workspace]` table to the "
    "package's manifest.\n"
)

STALE_HEAD = (
    "lint:fuzz-build: fuzz/Cargo.lock is stale — it would be rewritten by the build\n"
)
STALE_REMEDY = (
    "  fuzz/ is its own workspace: its lock names the parent crate's "
    "version and\n"
    "  the release step refreshes it (belt prepare-release)\n"
    "  fix locally with: cargo update --workspace --manifest-path "
    "fuzz/Cargo.toml\n"
)
NO_WORKSPACE = (
    "lint:fuzz-build: fuzz/Cargo.toml declares no [workspace] table — its "
    "resolution depends on where the checkout sits\n"
    "  a workspace above the checkout (a nested worktree) claims the crate; "
    "make it its own root\n"
    "  the belt requires an empty [workspace] table in fuzz/Cargo.toml:\n"
    "    [workspace]\n"
)
UNRESOLVED_HEAD = "lint:fuzz-build: the fuzz manifest does not resolve — cargo says:\n"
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
    "lint:fuzz-build: fuzz/ exists but cargo-fuzz is missing — pin it as a "
    "build input:\n"
    '  mise.toml: "cargo:cargo-fuzz" = "<version>" (installed before tasks, '
    "never mid-run)\n"
)
NO_LOCK = (
    "lint:fuzz-build: fuzz/Cargo.lock is not committed — an unlocked fuzz "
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
    ) -> None:
        """Plant a fuzz crate with a committed lock and the stubs; stand in it."""
        self.make_env = env
        self.capfd = capfd
        self.root = root / "repo"
        (self.root / "fuzz").mkdir(parents=True)
        (self.root / "fuzz" / "Cargo.lock").write_text("")
        self.stubs = root / "bin"
        self.stubs.mkdir()
        for name, text in (("cargo", CARGO_STUB), ("cargo-fuzz", CARGO_FUZZ_STUB)):
            self.stub(name, text)
        self.log = self.stubs / "calls.log"
        self.refusal = self.stubs / "refusal.txt"
        for name, value in env().items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("PATH", f"{self.stubs}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("PLANT_LOG", str(self.log))
        monkeypatch.setenv("PLANT_REFUSAL", str(self.refusal))
        monkeypatch.setenv("PLANT_FAILS", "")
        monkeypatch.setenv("MISE_TASK_NAME", "lint:fuzz-build")
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.chdir(self.root)
        self.git("init", "-q")
        self.git("add", "--", "fuzz/Cargo.lock")

    def stub(self, name: str, text: str) -> None:
        """Plant an executable in the row's tool directory."""
        path = self.stubs / name
        path.write_text(text)
        path.chmod(0o755)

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
) -> FuzzBuild:
    """Give each row its own FuzzBuild.

    Returns:
        The row's FuzzBuild.

    """
    root = Path(str(tmp_path)).resolve()
    return FuzzBuild(root, monkeypatch, capfd, env=env)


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


@pytest.mark.parametrize(
    "table",
    [
        "[workspace]\n",
        '[workspace]\nmembers = ["."]\n',
        "[workspace.metadata]\nx = 1\n",
    ],
)
def test_a_current_lock_builds(fuzz_build: FuzzBuild, table: str) -> None:
    """The probe passes, the build runs, the corpus replays, all reported."""
    fuzz_build.seed("parse", "a", "x")
    fuzz_build.seed("round_trip", "b", "y")
    fuzz_build.manifest(MANIFEST + "\n" + table)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, err) == (0, "")
    assert out == (
        "lint:fuzz-build: 2 target(s) build, lockfile current, "
        "2 committed seed(s) replay clean\n"
    )
    assert seeded(calls) == BOTH_SEEDED


def test_a_target_with_no_tracked_corpus_is_red(fuzz_build: FuzzBuild) -> None:
    """No tracked file under fuzz/corpus/<target>/ reds, naming it."""
    fuzz_build.manifest(MANIFEST + WORKSPACE)
    fuzz_build.seed("parse", "a", "x")
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out) == (1, "")
    assert err == NO_CORPUS.format(target="round_trip") + NO_CORPUS_REMEDY
    assert calls == BUILT


def test_an_untracked_corpus_is_no_corpus(fuzz_build: FuzzBuild) -> None:
    """A corpus on disk that git does not track is red: tracked files only."""
    fuzz_build.manifest(MANIFEST + WORKSPACE)
    fuzz_build.seed("parse", "a", "x")
    fuzz_build.seed("round_trip", "b", "y", track=False)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out) == (1, "")
    assert err == NO_CORPUS.format(target="round_trip") + NO_CORPUS_REMEDY
    assert calls == BUILT


def test_one_tracked_seed_per_target_passes(fuzz_build: FuzzBuild) -> None:
    """One seed is a corpus; an untracked sibling is never replayed."""
    fuzz_build.manifest(MANIFEST + WORKSPACE)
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
    fuzz_build.manifest(MANIFEST + WORKSPACE)
    fuzz_build.seed("parse", "a", "CRASH")
    fuzz_build.seed("round_trip", "b", "y")
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out) == (1, "")
    assert err == CRASHED.format(target="parse") + CRASHED_REMEDY + LIBFUZZER_SAYS
    assert seeded(calls) == BOTH_SEEDED


def test_the_replay_reads_a_directory_outside_the_tree(fuzz_build: FuzzBuild) -> None:
    """The replay never gets fuzz/corpus, and its scratch copy is removed."""
    fuzz_build.manifest(MANIFEST + WORKSPACE)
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
    lock = f"{fuzz_build.root}/fuzz/Cargo.lock"
    fuzz_build.manifest(MANIFEST + WORKSPACE)
    text = dialect.format(lock=lock)
    fuzz_build.refuse(text)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out) == (1, "")
    assert err == STALE_HEAD + STALE_REMEDY + text
    assert calls == [PROBE]


def test_no_workspace_table_reds_before_the_probe(fuzz_build: FuzzBuild) -> None:
    """Resolution must not depend on where the checkout sits."""
    fuzz_build.manifest(MANIFEST)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out, err) == (1, "", NO_WORKSPACE)
    assert calls == []


def test_another_probe_failure_passes_cargo_through(fuzz_build: FuzzBuild) -> None:
    """Cargo's own error, with no lockfile remedy that cannot help."""
    fuzz_build.manifest(MANIFEST + WORKSPACE)
    text = NESTED.format(root=fuzz_build.root)
    fuzz_build.refuse(text)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out) == (1, "")
    assert err == UNRESOLVED_HEAD + text
    assert "stale" not in err
    assert "cargo update" not in err
    assert calls == [PROBE]


def test_an_unparsable_manifest_is_left_to_cargo(fuzz_build: FuzzBuild) -> None:
    """The table check never claims a parse error as a missing table."""
    fuzz_build.manifest(MANIFEST + "[workspace\n")
    text = "error: failed to parse manifest at `fuzz/Cargo.toml`\n"
    fuzz_build.refuse(text)
    status, _, err, calls = fuzz_build.run_lint()
    assert status == 1
    assert err == UNRESOLVED_HEAD + text
    assert calls == [PROBE]


def test_a_crash_artifact_lands_in_the_scratch_directory(fuzz_build: FuzzBuild) -> None:
    """LibFuzzer's -artifact_prefix names the scratch copy, never the tree."""
    fuzz_build.manifest(MANIFEST + WORKSPACE)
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
    fuzz_build.manifest(MANIFEST + WORKSPACE)
    (fuzz_build.stubs / "cargo-fuzz").unlink()
    # git stays: the command asks it whether fuzz/ is tracked first.
    monkeypatch.setenv("PATH", support.git_only(fuzz_build.stubs))
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out, err) == (1, "", NO_CARGO_FUZZ)
    assert calls == []


def test_an_untracked_lock_is_red(fuzz_build: FuzzBuild) -> None:
    """A lockfile on disk that git does not track is no lockfile."""
    fuzz_build.manifest(MANIFEST + WORKSPACE)
    fuzz_build.git("rm", "-q", "--cached", "--", "fuzz/Cargo.lock")
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out, err) == (1, "", NO_LOCK)
    assert calls == []


STEPS = {"build": "fuzz build -s none", "list": "fuzz list"}


@pytest.mark.parametrize(("step", "code"), [("build", 3), ("list", 4)])
def test_a_failed_build_or_listing_ends_with_cargo_status(
    fuzz_build: FuzzBuild, monkeypatch: pytest.MonkeyPatch, step: str, code: int
) -> None:
    """Cargo's own status and words; nothing after the failed step runs."""
    fuzz_build.manifest(MANIFEST + WORKSPACE)
    fuzz_build.seed("parse", "a", "x")
    fuzz_build.seed("round_trip", "b", "y")
    monkeypatch.setenv("PLANT_FAILS", step)
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out, err) == (code, "", "")
    assert (
        calls
        == BUILT[
            : BUILT.index(f"fuzz {step} -s none" if step == "build" else "fuzz list")
            + 1
        ]
    )


def test_a_seed_that_cannot_be_copied_is_red(fuzz_build: FuzzBuild) -> None:
    """A tracked seed missing from disk: the copy names it and nothing replays."""
    fuzz_build.manifest(MANIFEST + WORKSPACE)
    fuzz_build.seed("parse", "a", "x")
    fuzz_build.seed("round_trip", "b", "y")
    (fuzz_build.root / "fuzz" / "corpus" / "parse" / "a").unlink()
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, out, err) == (1, "", UNCOPIED)
    assert calls == BUILT


def test_two_seeds_of_one_target_are_both_replayed(fuzz_build: FuzzBuild) -> None:
    """A target's second seed lands beside its first in the scratch copy."""
    fuzz_build.manifest(MANIFEST + WORKSPACE)
    fuzz_build.seed("parse", "a", "x")
    fuzz_build.seed("parse", "b", "x")
    fuzz_build.seed("round_trip", "c", "y")
    status, out, err, calls = fuzz_build.run_lint()
    assert (status, err) == (0, "")
    assert out == (
        "lint:fuzz-build: 2 target(s) build, lockfile current, "
        "3 committed seed(s) replay clean\n"
    )
    want: list[tuple[str, str]] = [("parse", "./a ./b "), ("round_trip", "./c ")]
    assert seeded(calls) == want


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
    (fuzz_build.root / "fuzz" / "Cargo.toml").write_text(MANIFEST + WORKSPACE)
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


def test_the_help_says_what_the_lint_holds(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, then the docstring's first line."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        fuzz_corpus.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[0] == "usage: belt fuzz-corpus [-h]", said[0]
    assert (
        "lint:fuzz-build, and the committed corpus of a cargo-fuzz target (#1889)."
        in said
    )


def test_a_git_that_cannot_answer_is_red_not_skipped(fuzz_build: FuzzBuild) -> None:
    """Git exiting 128: its words are the one finding, never the skip (#2013)."""
    fuzz_build.manifest(MANIFEST + WORKSPACE)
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
