"""Table tests for audit:mutants' Rust leg, belt/mutants_rust.py (#1355, #2191).

The leg runs in process, in a planted git tree, with `cargo` as a stub
on PATH. The stub answers `metadata` with the workspace the row plants,
`mutants --list` with the mutant names the row plants (all of them
under `--no-config`, the configured subset otherwise, less any name an
`--exclude-re` on the command line matches, as cargo-mutants adds
command-line exclusions to the config's), and a mutation run by writing
the `outcomes.json` and `missed.txt` the row plants into the `--output`
directory and exiting with the row's status. `rustc` names a host of the
row's own. A run with survivors is checked, the stub answering `check` with
the dep-info the row plants, and weekly it is measured: the stub answers
`llvm-cov` and `nextest` as cargo-llvm-cov's plugins do, the report the lcov
text the row plants. Every call is logged, with
the ICU mark of the major it was compiled at, and what a mutation run is
given is logged apart, beside the same mark; a run
writes a line into the tracked file PLANT_LEFT names, as a tool or a test
that changed the tree would. A row runs with `CI` unset, as in a clone,
unless it says otherwise. Each row
asserts the exact calls and the exact messages, so a row cannot pass by
stopping somewhere else.

gate_surface.py is the real one. Postgres provisioning is the one
thing replaced: pgrx_env's `provision`, `check` and `compile_env` are
stand-ins that log, because provisioning is pgrx_env.py's to prove and
needs a Postgres.

GIT ENVIRONMENT IS SCRUBBED (#857): git exports GIT_DIR to hooks run in
a linked worktree, and a fixture that inherited it would write into the
caller's index when this suite runs from the pre-push hook.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher, pgrx_env, pinned, session
from belt import mutants_rust as helper
from belt.mutation_tools import CARGO_MUTANTS
from belt.no_repository import NO_REPOSITORY
from belt.skipped import Skip
from belt.tree import ROOT
from tests.support import sessions, standins, trees
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


# The words a planted refusal carries (#2675).
PLANTED = "planted refusal"


# The task that runs the leg, whose name its findings carry (#1934).
TASK = "audit:mutants"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


LABEL = "audit:mutants: rust"
CONFIG = ".cargo/mutants.toml"


CARGO_STUB = """#!/usr/bin/env bash
debug="${CARGO_PROFILE_DEV_DEBUG:-unset} ${CARGO_PROFILE_TEST_DEBUG:-unset}"
building="${CARGO_INCREMENTAL:-unset} ${debug}"
persistence="${PROPTEST_DISABLE_FAILURE_PERSISTENCE:-unset}"
building+=" ${persistence}"
mark=""
[[ -z ${BINDGEN_EXTRA_CLANG_ARGS:-} ]] || mark=" [${BINDGEN_EXTRA_CLANG_ARGS}]"
printf 'cargo %s%s\\n' "$*" "${mark}" >> "${PLANT_LOG}"
# A listing less every name the command line's --exclude-re matches.
listing() {
  local file="$1" prev="" patterns=()
  shift
  for word in "$@"; do
    [[ ${prev} != --exclude-re ]] || patterns+=("${word}")
    prev="${word}"
  done
  python3 -c 'import re, sys
patterns = [re.compile(p) for p in sys.argv[2:]]
for name in open(sys.argv[1]):
    if not any(p.search(name.rstrip("\\n")) for p in patterns):
        sys.stdout.write(name)' "${file}" ${patterns[@]+"${patterns[@]}"}
}
# The diff a call is handed, kept: the leg removes its scratch directory.
prev=""
for word in "$@"; do
  [[ ${prev} != --in-diff ]] || cp "${word}" "${PLANT_DIFF}"
  prev="${word}"
done
case "$*" in
  "metadata --no-deps --format-version 1 --locked")
    sed "s|@TARGET@|${CARGO_TARGET_DIR:-target}|" "${PLANT_METADATA}"
    exit "${PLANT_METADATA_STATUS:-0}"
    ;;
  "mutants --list --no-config --in-diff "*) cat "${PLANT_TOUCHED}" ;;
  "mutants --list --no-config "*)
    cat "${PLANT_ALL}"
    exit "${PLANT_LIST_STATUS:-0}"
    ;;
  "mutants --list --shard "*) listing "${PLANT_SHARD}" "$@" ;;
  "mutants --list "*"--features pg_test") listing "${PLANT_EXTENSION}" "$@" ;;
  "mutants --list "*) listing "${PLANT_LISTED}" "$@" ;;
  "mutants --output "*" --cargo-test-arg=--doc "*)
    printf '%s\\n' "${building}" >> "${PLANT_BUILDING}"
    out="$3/mutants.out"
    mkdir -p "${out}"
    capped="$3/../limits/capped"
    [[ -z ${PLANT_DOC_CAPPED:-} ]] || echo "${PLANT_DOC_CAPPED}" >> "${capped}"
    cp "${PLANT_DOC_CAUGHT}" "${out}/caught.txt"
    cp "${PLANT_DOC_TIMEOUT}" "${out}/timeout.txt"
    [[ -z ${PLANT_DOC_LEFT:-} ]] || echo "// left" >> "${PLANT_DOC_LEFT}"
    exit "${PLANT_DOC_STATUS:-0}"
    ;;
  "mutants --output "*)
    env > "${PLANT_ENVIRONMENT}"
    printf '%s%s\\n' "${building}" "${mark}" >> "${PLANT_BUILDING}"
    [[ ! -e $3/limits/order.toml ]] || cp "$3/limits/order.toml" "${PLANT_ORDER}"
    out="$3/mutants.out"
    mkdir -p "${out}"
    [[ -z ${PLANT_ENDED:-} ]] || echo "${PLANT_ENDED}" >> "$3/limits/ended"
    [[ -z ${PLANT_CAPPED:-} ]] || echo "${PLANT_CAPPED}" >> "$3/limits/capped"
    cp "${PLANT_TIMEOUT}" "${out}/timeout.txt"
    [[ ! -f ${PLANT_OUTCOMES} ]] || cp "${PLANT_OUTCOMES}" "${out}/outcomes.json"
    cp "${PLANT_MISSED}" "${out}/missed.txt"
    [[ -z ${PLANT_LEFT:-} ]] || echo "// left" >> "${PLANT_LEFT}"
    exit "${PLANT_STATUS:-0}"
    ;;
  "llvm-cov show-env --sh --remap-path-prefix")
    echo "export LLVM_PROFILE_FILE='${CARGO_TARGET_DIR}/run-%p.profraw'"
    ;;
  "llvm-cov clean --workspace") ;;
  "nextest run --no-run "*|"test --no-run "*)
    printf '%s%s\\n' "${building}" "${mark}" >> "${PLANT_BUILDING}"
    [[ $* != *" ${PLANT_BROKEN:-none} "* ]] || exit 101
    ;;
  "nextest run "*)
    echo "${CARGO_TARGET_DIR}" >> "${PLANT_BUILT}"
    echo "nextest ${debug}" >> "${PLANT_DEBUG}"
    printf '%s\\n' "${GIT_DIR:-}" "${GIT_INDEX_FILE:-}" > "${PLANT_BUILT}.git"
    echo "${persistence}" > "${PLANT_PERSISTENCE}"
    [[ -z ${PLANT_UNMEASURED:-} ]] || exit 0
    : > "${LLVM_PROFILE_FILE}"
    exit "${PLANT_TESTS_STATUS:-0}"
    ;;
  "check "*)
    mkdir -p "${CARGO_TARGET_DIR}/debug/deps"
    echo "${CARGO_TARGET_DIR}" >> "${PLANT_BUILT}"
    printf '%s: %s\\n' "$3" "${RUSTFLAGS:-}" >> "${PLANT_FLAGS}"
    echo "check ${debug}" >> "${PLANT_DEBUG}"
    cp "${PLANT_CHECKED}" "${CARGO_TARGET_DIR}/debug/deps/$3.d"
    exit "${PLANT_CHECK_STATUS:-0}"
    ;;
  "llvm-cov report "*"--lcov --output-path "*) cp "${PLANT_LCOV}" "${!#}" ;;
  *) exit 99 ;;
esac
"""
CARGO_MUTANTS_STUB = "#!/usr/bin/env bash\nexit 99\n"
# The platform the stub compiler is, which no other tool here names.
HOST = "planted-unknown-host"
RUSTC_STUB = f"""#!/usr/bin/env bash
case "$*" in
  "--print host-tuple") echo {HOST}; exit "${{PLANT_HOST_STATUS:-0}}" ;;
  -vV) echo "release: 1.100.1" ;;
  *) exit 99 ;;
esac
"""
RUSTUP_STUB = "#!/usr/bin/env bash\necho llvm-tools\n"
# How a run names the runner of its test programs, spelled `RUNNER` in
# the calls the rows compare.
RUNNER = re.compile(
    rf'--cargo-arg=--config=target\.{HOST}\.runner=(?P<words>\["[^]]*"\])'
)

SURVIVOR = "src/lib.rs:12:5: replace answer -> u32 with 0"
NAMES = [
    "src/lib.rs:7:5: replace banner -> String with String::new()",
    SURVIVOR,
    "src/lib.rs:20:9: replace == with != in check",
]
# A mutation run, as `calls` spells the flags every one starts with.
RUN = "cargo mutants --output OUT --caught --unviable RUNNER"
# How a run, or a listing, names the plain package most rows plant.
ALPHA = "--package alpha --all-features"
# How a plain package's run has its tests run, and its survivors' run (#3217).
NEXTEST = (
    "--test-tool=nextest --cargo-test-arg=--no-tests=pass"
    " --cargo-test-arg=--tool-config-file=belt:ORDER"
)
DOC_TESTS = "--cargo-test-arg=--doc"
METADATA = "cargo metadata --no-deps --format-version 1 --locked"
REASON = (
    "  an exclusion records a mutant the suite cannot kill;"
    " say why, one # line above each entry"
)
MARK = "// mutants:equivalent"
SPELLING = f"{MARK} <mutation>: <reason>"
RED = [
    (
        f"{LABEL}: red — delete code a survivor proves redundant,"
        " kill each survivor with an assertion,"
        " or record an equivalent mutant at its site"
    ),
    f"  on its line or the line above: {SPELLING}",
]
# The site whose mutant the record rows explain: NAMES[2], line 20.
EQUAL = "replace == with !="
DERIVED = r"^src/lib\.rs:20:[0-9]+: replace == with !=( in .*)?$"
FORM = (
    f"  {SPELLING} — the mutation is cargo-mutants' own text"
    " for the mutant, without its ' in <function>'"
)
# What a run is given for its builds and for proptest, and what a caller
# says instead.
BUILDING = "1 none none 1"
CALLERS = {
    "CARGO_INCREMENTAL": "0",
    "CARGO_PROFILE_DEV_DEBUG": "full",
    "CARGO_PROFILE_TEST_DEBUG": "full",
    "PROPTEST_DISABLE_FAILURE_PERSISTENCE": "0",
}
# The variable a stand-in compile_env sets, and the mark it gives.
ICU = "BINDGEN_EXTRA_CLANG_ARGS"


def limits(label: str, cpu: int = 0, capped: int = 0, timed_out: int = 0) -> str:
    """Spell the line on what ended at a limit (#3173).

    Returns:
        The line, under the leg's label.

    """
    return (
        f"{label}: ended at a limit: {cpu} test runs by the CPU limit,"
        f" {capped} by the memory cap,"
        f" {timed_out} mutants by the tool's own timeout"
    )


def counted(label: str, mutants: int, killed: int, **others: int) -> str:
    """Spell the line that sums a run up, a count not given being zero.

    Returns:
        The line, under the leg's label; the gate's, whose survivors' lines
        nothing measured, counts none not covered (#3907).

    """
    survived, not_covered, not_built, excluded = (
        others.get(name, 0)
        for name in ("survived", "not_covered", "not_built", "excluded")
    )
    uncovered = "" if label.startswith(GATED) else f" {not_covered} not covered,"
    return (
        f"{label}: {mutants} mutants, {killed} killed, {survived} survived,"
        f"{uncovered} {not_built} not built here, {excluded} excluded"
    )


def compiling(label: str, count: int = 1) -> str:
    """Spell the line that says it is asked which files were built (#3907).

    Returns:
        The line, under the leg's label.

    """
    return (
        f"{label}: workspace: compiling every target, to see which files are"
        f" built, for {count} survivors"
    )


def measuring(label: str, count: int = 1) -> str:
    """Spell the line that says the survivors' lines are measured (#3175).

    Returns:
        The line, under the leg's label.

    """
    return (
        f"{label}: workspace: measuring which lines its tests run,"
        f" for {count} survivors"
    )


def package(
    name: str,
    root: str,
    *,
    default: list[str] | None = None,
    doc_tests: bool = False,
    harness: bool = False,
) -> dict[str, object]:
    """Plant one workspace member as `cargo metadata` reports it.

    A `default` makes the member a pgrx extension declaring pg17 and pg18,
    with that list as its `default` feature. `doc_tests` is whether cargo
    runs doc tests of its library, a second target of the member's.
    `harness` marks it as cargo-fuzz does.

    Returns:
        The package record.

    """
    features: dict[str, list[str]] = {"default": []}
    deps: list[dict[str, str]] = []
    if default is not None:
        features = {
            "default": default,
            "pg_test": [],
            "pg17": ["pgrx/pg17"],
            "pg18": ["pgrx/pg18"],
        }
        deps = [{"name": "pgrx"}]
    return {
        "id": f"path+file://{root}/{name}#{name}@1.0.0",
        "name": name,
        "version": "1.0.0",
        "publish": None,
        "metadata": {"cargo-fuzz": True} if harness else None,
        "dependencies": deps,
        "features": features,
        "targets": [
            {"kind": ["bin"], "crate_types": ["bin"], "doctest": False},
            {"kind": ["lib"], "crate_types": ["lib"], "doctest": doc_tests},
        ],
        "manifest_path": f"{root}/{name}/Cargo.toml",
    }


def outcomes(
    total: int, caught: int, missed: int, timeout: int = 0
) -> dict[str, object]:
    """Plant the counts cargo-mutants 27.1.0 writes to outcomes.json.

    Returns:
        The outcomes record, its `outcomes` list left empty: the leg reads
        only the counts.

    """
    return {
        "total_mutants": total,
        "missed": missed,
        "caught": caught,
        "timeout": timeout,
        "unviable": total - caught - missed - timeout,
        "success": 0,
        "cargo_mutants_version": "27.1.0",
        "outcomes": [],
    }


def dep_info(*paths: str) -> str:
    """Spell the dep-info cargo 1.97.1 has rustc write of what it read.

    Returns:
        The rule of what was built, then one of its own for each file.

    """
    spelled = [path.replace(" ", "\\ ") for path in paths]
    return "\n\n".join([
        f"/scratch/debug/deps/alpha-1.d: {' '.join(spelled)}",
        "".join(f"{path}:\n" for path in spelled),
    ])


@dataclass(frozen=True)
class Ran:
    """One run of the leg: its status, what it printed, the stub's calls."""

    returncode: int
    stdout: str
    stderr: str
    log: list[str]


class Planted:
    """A planted tree, a stub PATH, and stand-ins for pgrx_env's steps."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        env: support.Env,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        store: standins.Store,
    ) -> None:
        """Plant a git tree, the stubs and the stand-ins the leg calls."""
        self.make_env = env
        self.monkeypatch = monkeypatch
        self.caps = sessions.bare(monkeypatch)
        self.capfd = capfd
        self.tmp = tmp_path
        self.tree = self.tmp / "tree"
        self.tree.mkdir()
        self.bins = self.tmp / "bin"
        for name, body in {
            "cargo": CARGO_STUB,
            "cargo-mutants": CARGO_MUTANTS_STUB,
            "rustc": RUSTC_STUB,
            "rustup": RUSTUP_STUB,
        }.items():
            store.toolchain(self.bins / name, body)
        self.log = self.tmp / "log"
        self.log.touch()
        self.files = {
            name: self.tmp / name
            for name in (
                "metadata.json",
                "all",
                "listed",
                "extension",
                "outcomes.json",
                "missed",
                "timeout",
                "doc-caught",
                "doc-timeout",
                "lcov",
                "checked",
                "flags",
                "shard",
                "touched",
                "diff",
                "building",
                "order",
                "environment",
                "output",
                "built",
                "persistence",
                "debug",
            )
        }
        # What the row's environment adds to the suite's.
        self.env = {
            "PATH": f"{self.bins}{os.pathsep}{os.environ['PATH']}",
            "PLANT_LOG": str(self.log),
            "PLANT_METADATA": str(self.files["metadata.json"]),
            "PLANT_ALL": str(self.files["all"]),
            "PLANT_LISTED": str(self.files["listed"]),
            "PLANT_EXTENSION": str(self.files["extension"]),
            "PLANT_OUTCOMES": str(self.files["outcomes.json"]),
            "PLANT_MISSED": str(self.files["missed"]),
            "PLANT_TIMEOUT": str(self.files["timeout"]),
            "PLANT_DOC_CAUGHT": str(self.files["doc-caught"]),
            "PLANT_DOC_TIMEOUT": str(self.files["doc-timeout"]),
            "PLANT_LCOV": str(self.files["lcov"]),
            "PLANT_CHECKED": str(self.files["checked"]),
            "PLANT_FLAGS": str(self.files["flags"]),
            "PLANT_SHARD": str(self.files["shard"]),
            "PLANT_TOUCHED": str(self.files["touched"]),
            "PLANT_DIFF": str(self.files["diff"]),
            "PLANT_BUILDING": str(self.files["building"]),
            "PLANT_ORDER": str(self.files["order"]),
            "PLANT_ENVIRONMENT": str(self.files["environment"]),
            "PLANT_BUILT": str(self.files["built"]),
            "PLANT_PERSISTENCE": str(self.files["persistence"]),
            "PLANT_DEBUG": str(self.files["debug"]),
            "GITHUB_OUTPUT": str(self.files["output"]),
        }
        # What the stand-ins answer: the default major `provision` names,
        # whether it provisions, and the majors with no ICU headers.
        self.default: str | None = None
        self.provisioned = True
        self.unpinned: set[str] = set()
        # The environment each stand-in was handed, in call order.
        self.handed: list[Mapping[str, str]] = []
        monkeypatch.delenv("CI", raising=False)
        self.git("init", "-q")

    def say(self, line: str) -> None:
        """Log a stand-in's call beside the stub cargo's."""
        with self.log.open("a") as out:
            out.write(f"{line}\n")

    def provision(self, env: Mapping[str, str]) -> str | None:
        """Stand in for `pgrx_env.provision`: log, and name the default.

        Returns:
            The planted default major.

        Raises:
            RefusedError: the row plants a failed provisioning.

        """
        self.say("provision")
        self.handed.append(env)
        if not self.provisioned:
            raise findings.RefusedError(PLANTED)
        return self.default

    def check(self, major: str, env: Mapping[str, str]) -> dict[str, str]:
        """Stand in for `pgrx_env.check`: refuse an unpinned major.

        Returns:
            No SDK correction.

        Raises:
            RefusedError: the row plants no ICU headers for `major`.

        """
        self.handed.append(env)
        if major in self.unpinned:
            raise findings.RefusedError(PLANTED)
        return {}

    def compile_env(self, major: str | None, env: Mapping[str, str]) -> dict[str, str]:
        """Stand in for `pgrx_env.compile_env`: log the major, give its mark.

        Returns:
            The mark the stub cargo logs; nothing for no major.

        """
        self.handed.append(env)
        if major is None:
            return {}
        self.say(f"major {major}")
        return {ICU: f"-Iicu-pg{major}"}

    def git(self, *args: str) -> None:
        """Run git in the planted tree, scrubbed of the caller's git state."""
        subprocess.run(
            ["git", *args],
            cwd=self.tree,
            env=self.make_env(MISE_TASK_NAME=TASK),
            check=True,
        )

    def track(self, path: str, text: str) -> None:
        """Write a file into the planted tree and track it."""
        target = self.tree / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        self.git("add", path)

    def commit(self) -> str:
        """Commit everything planted.

        Returns:
            The commit.

        """
        self.git("add", "-A")
        self.git("commit", "-q", "--no-gpg-sign", "-m", "planted")
        done = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=self.tree,
            env=self.make_env(),
            check=True,
            capture_output=True,
            text=True,
        )
        return done.stdout.strip()

    def plant(
        self,
        *packages: dict[str, object],
        config: str = "",
        listed: list[str] | None = None,
        result: dict[str, object] | None = None,
        missed: list[str] | None = None,
        shard: list[str] | None = None,
    ) -> None:
        """Track a workspace and its config; plant what the stub answers."""
        self.track("Cargo.toml", "[workspace]\n")
        self.track(CONFIG, config)
        root = str(self.tree)
        metadata: dict[str, object] = {
            "packages": list(packages),
            "workspace_members": [p["id"] for p in packages],
            "workspace_root": root,
            # The stub answers with CARGO_TARGET_DIR here, as cargo does.
            "target_directory": "@TARGET@",
        }
        self.files["metadata.json"].write_text(json.dumps(metadata))
        self.files["all"].write_text("\n".join(NAMES) + "\n")
        chosen = NAMES if listed is None else listed
        for name in ("listed", "extension"):
            self.files[name].write_text("\n".join(chosen) + "\n")
        if result is not None:
            self.files["outcomes.json"].write_text(json.dumps(result))
        self.files["missed"].write_text("".join(f"{m}\n" for m in missed or []))
        for name in ("timeout", "doc-caught", "doc-timeout", "lcov"):
            self.files[name].touch()
        self.files["checked"].write_text(dep_info("src/lib.rs"))
        self.files["shard"].write_text("".join(f"{m}\n" for m in shard or []))

    def enter(self, **env: str) -> None:
        """Step into the planted tree, with the stubs and stand-ins in place."""
        for name, value in (self.env | env).items():
            self.monkeypatch.setenv(name, value)
        self.monkeypatch.chdir(self.tree)
        self.monkeypatch.setattr(pgrx_env, "provision", self.provision)
        self.monkeypatch.setattr(pgrx_env, "check", self.check)
        self.monkeypatch.setattr(pgrx_env, "compile_env", self.compile_env)

    def run_leg(self, *argv: str, **env: str) -> Ran:
        """Run the leg in the planted tree, in this process.

        Returns:
            Its status, what it printed, and the stub's call log.

        """
        self.enter(**env)
        self.capfd.readouterr()
        status = launcher.ended(lambda: helper.main([*argv]))
        out, err = self.capfd.readouterr()
        return Ran(status, out, err, self.log.read_text().splitlines())


@pytest.fixture
def planted(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd, store=store)


def calls(log: list[str]) -> list[str]:
    """Spell each logged call with the leg's scratch paths blanked.

    Returns:
        The log, `--output <dir>` written as `--output OUT`,
        `--in-diff <file>` as `--in-diff DIFF`, the file nextest takes its
        order from as `ORDER` and the flag that names the test programs'
        runner as `RUNNER`.

    """
    spelled = []
    for logged in log:
        line = re.sub(r"(?<==belt:)\S+/order\.toml", "ORDER", logged)
        words = RUNNER.sub("RUNNER", line).split(" ")
        if words[1:3] == ["mutants", "--output"]:
            words[3] = "OUT"
        if "--in-diff" in words:
            words[words.index("--in-diff") + 1] = "DIFF"
        spelled.append(" ".join(words))
    return spelled


def mutating(log: list[str]) -> list[str]:
    """Keep the calls of cargo-mutants, spelled as `calls` spells them.

    Returns:
        Each listing and each run, without what measured its survivors.

    """
    return [call for call in calls(log) if call.startswith("cargo mutants ")]


def covering(log: list[str]) -> list[str]:
    """Keep the calls that measure which lines the tests run.

    Returns:
        Each start of the tests and of cargo-llvm-cov, none where no line
        was measured.

    """
    return [c for c in log if c.startswith(("cargo nextest run ", "cargo llvm-cov "))]


def test_no_config_skips_clean_by_name(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """No .cargo/mutants.toml: exit 0, named, nothing called."""
    planted.track("Cargo.toml", "[workspace]\n")
    out = flushed()
    ran = planted.run_leg()
    assert ran.returncode == 0, ran.stderr
    line = f"{LABEL}: no {CONFIG} tracked, skipped\n"
    assert (out.at, out.getvalue()) == ([line], line)
    assert ran.log == []


def test_the_adopting_config_or_the_skip(
    planted: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2895): the tracked config, or its skip."""
    monkeypatch.chdir(planted.tree)
    assert CARGO_MUTANTS.adoption() == Skip(f"no {CONFIG} tracked")
    planted.track(CONFIG, "")
    assert CARGO_MUTANTS.adoption() == CONFIG


def test_untracked_config_is_not_adoption(planted: Planted) -> None:
    """A config on disk that git does not track adopts nothing."""
    planted.track("Cargo.toml", "[workspace]\n")
    (planted.tree / ".cargo").mkdir()
    (planted.tree / CONFIG).write_text("")
    ran = planted.run_leg()
    assert ran.returncode == 0, ran.stderr
    want = [f"{LABEL}: no {CONFIG} tracked, skipped"]
    assert ran.stdout.splitlines() == want
    assert ran.log == []


def test_clean(planted: Planted) -> None:
    """Every mutant killed: exit 0 and the summary line."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    planted.default = "18"
    ran = planted.run_leg()
    assert ran.returncode == 0, ran.stderr
    want = [
        f"{LABEL}: mutating workspace (3 mutants, 0 excluded)",
        counted(LABEL, 3, 3),
        limits(LABEL),
    ]
    assert ran.stdout.splitlines() == want
    assert not ran.stderr
    want = [
        METADATA,
        "cargo mutants --list --no-config --package alpha --all-features",
        "cargo mutants --list --package alpha --all-features",
        f"{RUN} {NEXTEST} --package alpha --all-features",
    ]
    assert calls(ran.log) == want


def test_one_survivor_is_red_with_file_and_line(planted: Planted) -> None:
    """A survivor: red, printed as file:line:col and the mutation."""
    planted.plant(
        package("alpha", str(planted.tree)),
        result=outcomes(3, 2, 1),
        missed=[SURVIVOR],
    )
    ran = planted.run_leg(PLANT_STATUS="2")
    assert ran.returncode == 1
    want = [
        f"{LABEL}: mutating workspace (3 mutants, 0 excluded)",
        compiling(LABEL),
        measuring(LABEL),
        f"{LABEL}: survived: {SURVIVOR}",
        counted(LABEL, 3, 2, survived=1),
        limits(LABEL),
    ]
    assert ran.stdout.splitlines() == want
    assert ran.stderr.splitlines()[1:] == RED


def runner_words(log: list[str]) -> list[str]:
    """Read what cargo is told to put before each test program.

    Returns:
        The words, from the one mutation run logged.

    """
    (run,) = [line for line in log if line.startswith("cargo mutants --output ")]
    match = RUNNER.search(run)
    assert match is not None
    words = decoded.as_array(decoded.load_json(match["words"].encode()), "runner")
    return [decoded.as_str(word, "word") for word in words]


def under_the_cap(limits: Path) -> list[str]:
    """Write out what starts a program under the memory cap alone.

    Returns:
        The words, the cap's file in the run's directory.

    """
    belt = [sys.executable, "-I", str(ROOT), "limited"]
    return [*belt, "--data", "2147483648", "--capped", str(limits / "capped")]


def test_each_test_program_is_started_under_its_limits(planted: Planted) -> None:
    """Cargo's runner for the host is `belt limited`, its directory named there.

    A path with a space stays one word, and no variable names the directory.
    """
    spaced = planted.tmp / "a scratch"
    spaced.mkdir()
    planted.monkeypatch.setattr(tempfile, "tempdir", str(spaced))
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    ran = planted.run_leg()
    assert ran.returncode == 0, ran.stderr
    words = runner_words(ran.log)
    folder = Path(words[words.index("--limits") + 1])
    assert folder.is_relative_to(spaced)
    assert folder.parts[-2:] == ("workspace", "limits")
    learning = ["--limits", str(folder), "--order", str(folder / "order.toml")]
    assert words == [*under_the_cap(folder), *learning]
    assert str(folder) not in planted.files["environment"].read_text()


def test_a_compiler_that_names_no_host_stops_the_leg(planted: Planted) -> None:
    """Its own words above, and nothing is mutated without the limits."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    ran = planted.run_leg(PLANT_HOST_STATUS="1")
    assert ran.returncode == 1
    assert ran.stderr == f"{LABEL}: rustc --print host-tuple exited 1\n"
    assert not [c for c in mutating(ran.log) if "--output" in c]


def test_what_ended_at_a_limit_is_said(planted: Planted) -> None:
    """Each limit's runs counted, the tool's own timeouts named (#3173, #3211).

    The compiler shares cargo's session, so the session has no cap.
    """
    root = str(planted.tree)
    planted.plant(
        package("alpha", root),
        package("ext", root, default=["pg18"]),
        result=outcomes(3, 2, 0, 1),
    )
    planted.files["timeout"].write_text(f"{NAMES[2]}\n")
    planted.default = "18"
    ran = planted.run_leg(
        PLANT_STATUS="3", PLANT_ENDED="alpha-1a2b", PLANT_CAPPED="ext-3c"
    )
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines()[-4:] == [
        counted(LABEL, 6, 6),
        f"{LABEL}: timed out: {NAMES[2]}",
        f"{LABEL}: timed out: {NAMES[2]}",
        limits(LABEL, cpu=2, capped=2, timed_out=2),
    ]
    assert planted.caps.asked == [None, None]


def lcov(path: str, **hits: int) -> str:
    """Write cargo llvm-cov's report of one file (`l12=0`: line 12, never run).

    Returns:
        The tracefile.

    """
    lines = [f"DA:{name.removeprefix('l')},{count}" for name, count in hits.items()]
    return "\n".join([f"SF:{path}", *lines, "end_of_record", ""])


def test_a_survivor_no_test_reaches_is_not_covered(planted: Planted) -> None:
    """One's line ran and the other's did not: each its own verdict (#3175).

    The tests are run as `belt measured` runs them, the run's packages under
    its own environment, and built in the leg's scratch. Both are red.
    """
    planted.plant(
        package("alpha", str(planted.tree)),
        result=outcomes(3, 1, 2),
        missed=[SURVIVOR, NAMES[2]],
    )
    planted.files["lcov"].write_text(lcov("src/lib.rs", l12=3, l20=0))
    folder = planted.tmp / "summary"
    ran = planted.run_leg(PLANT_STATUS="2", MUTANTS_SUMMARY_DIR=str(folder))
    assert ran.returncode == 1
    assert ran.stdout.splitlines() == [
        f"{LABEL}: mutating workspace (3 mutants, 0 excluded)",
        compiling(LABEL, 2),
        measuring(LABEL, 2),
        f"{LABEL}: survived: {SURVIVOR}",
        f"{LABEL}: not covered: {NAMES[2]} — add a test that runs this line",
        counted(LABEL, 3, 1, survived=1, not_covered=1),
        limits(LABEL),
    ]
    after = ran.log[ran.log.index(CHECK) :]
    report = after.pop()
    start = "cargo llvm-cov report --remap-path-prefix --lcov --output-path "
    assert report.startswith(start)
    export = Path(report.removeprefix(start))
    assert ran.stderr.splitlines() == [
        f"{LABEL}: rust-export: kept {export}",
        *RED,
    ]
    assert (folder / "rust.tsv").read_text() == "1/1\t3\t1\t2\t0\twhole\n"
    assert after == [
        CHECK,
        METADATA,
        "cargo llvm-cov show-env --sh --remap-path-prefix",
        "cargo llvm-cov clean --workspace",
        "cargo nextest run --package alpha --all-features",
        METADATA,
        METADATA,
        "cargo llvm-cov show-env --sh --remap-path-prefix",
    ]
    # Built and kept in the run's own scratch, which goes with the leg.
    assert export.parts[-3:-1] == ("workspace", "coverage")
    check, tests = map(Path, planted.files["built"].read_text().splitlines())
    assert check == export.parent.with_name("built")
    assert tests.parent.parent == export.parent
    assert "CARGO_TARGET_DIR" not in os.environ


@pytest.mark.parametrize(
    ("path", "line"),
    [("src/lib.rs", "l11"), ("src/other.rs", "l12")],
    ids=["another line", "another file"],
)
def test_a_line_the_measurement_does_not_name_says_nothing(
    planted: Planted, path: str, line: str
) -> None:
    """Only a line counted at zero was not run; any other survivor stands."""
    planted.plant(
        package("alpha", str(planted.tree)), result=outcomes(3, 2, 1), missed=[SURVIVOR]
    )
    planted.files["lcov"].write_text(lcov(path, **{line: 0}))
    ran = planted.run_leg(PLANT_STATUS="2")
    assert f"{LABEL}: survived: {SURVIVOR}" in ran.stdout.splitlines()
    assert "not covered: " not in ran.stdout


def test_a_survivor_is_found_by_its_path_from_the_workspace_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The report's key is cargo-mutants' own, whatever directory this is (#3372)."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    source = "src/lib.rs"
    monkeypatch.setattr(helper, "built", lambda _: {Path(source).resolve()})
    monkeypatch.setattr(helper, "measure", lambda _: {source: {12: 3, 20: 0}})
    run = replace(run_of(tmp_path, {}), target=helper.Target("a", [], {}))
    verdict = helper.Verdict(survived=2)
    helper.class_survivors(verdict, run, [SURVIVOR, NAMES[2]])
    assert verdict.not_covered == [NAMES[2]]
    assert verdict.survivors == [SURVIVOR]
    assert verdict.not_built == []


def doc_testing(count: int, label: str = LABEL) -> str:
    """Spell the line that says a run's survivors go to the doc tests (#3217).

    Returns:
        The line, under the leg's label.

    """
    return f"{label}: workspace: running its doc tests for {count} survivors"


def test_the_doc_tests_judge_what_nextest_leaves(planted: Planted) -> None:
    """Each survivor by its whole name, escaped, in the packages with doc tests.

    One is caught and one timed out: both are killed, and what is measured
    is the one left. What the memory cap ended in each run is counted once,
    and a mutant the second names that never survived is not counted again.
    """
    root = str(planted.tree)
    planted.plant(
        package("alpha", root, doc_tests=True),
        package("beta", root),
        result=outcomes(4, 1, 3),
        missed=NAMES,
    )
    other = "src/lib.rs:30:1: replace other with ()"
    planted.files["doc-caught"].write_text(f"{NAMES[0]}\n")
    planted.files["doc-timeout"].write_text(f"{NAMES[2]}\n{other}\n")
    ran = planted.run_leg(
        PLANT_STATUS="2",
        PLANT_DOC_STATUS="3",
        PLANT_ENDED="alpha-1a2b",
        PLANT_CAPPED="alpha-1a2b",
        PLANT_DOC_CAPPED="rust_out",
    )
    assert ran.returncode == 1
    assert ran.stdout.splitlines() == [
        f"{LABEL}: mutating workspace (3 mutants, 0 excluded)",
        doc_testing(3),
        compiling(LABEL),
        measuring(LABEL),
        f"{LABEL}: survived: {SURVIVOR}",
        counted(LABEL, 4, 3, survived=1),
        f"{LABEL}: timed out: {NAMES[2]}",
        limits(LABEL, cpu=1, capped=2, timed_out=1),
    ]
    assert ran.stderr.splitlines()[1:] == RED
    names = (
        r"--re ^src/lib\.rs:7:5: replace banner \-> String with String::new\(\)$"
        r" --re ^src/lib\.rs:12:5: replace answer \-> u32 with 0$"
        r" --re ^src/lib\.rs:20:9: replace == with != in check$"
    )
    both = "--package alpha --package beta --all-features"
    assert mutating(ran.log)[2:] == [
        f"{RUN} {NEXTEST} {both}",
        f"{RUN} {DOC_TESTS} {names} --package alpha --all-features",
    ]
    first, second = (c for c in ran.log if c.startswith("cargo mutants --output "))
    out = Path(first.split(" ")[3])
    kept = out / "limits"
    assert second.split(" ")[3] == str(out / "doc-tests")
    # One directory, and a doc test learns no CPU time in it.
    learning = ["--limits", str(kept), "--order", str(kept / "order.toml")]
    assert runner_words([first]) == [*under_the_cap(kept), *learning]
    assert runner_words([second]) == under_the_cap(kept)
    # The two passes, the measurement and a check of each crate.
    assert planted.caps.asked == [None] * 5


def test_the_doc_tests_can_leave_no_survivor(planted: Planted) -> None:
    """The last one caught: the leg is green, and nothing is measured."""
    planted.plant(
        package("alpha", str(planted.tree), doc_tests=True),
        result=outcomes(3, 2, 1),
        missed=[SURVIVOR],
    )
    planted.files["doc-caught"].write_text(f"{SURVIVOR}\n")
    ran = planted.run_leg(PLANT_STATUS="2")
    assert (ran.returncode, ran.stderr) == (0, "")
    assert ran.stdout.splitlines() == [
        f"{LABEL}: mutating workspace (3 mutants, 0 excluded)",
        doc_testing(1),
        counted(LABEL, 3, 3),
        limits(LABEL),
    ]
    assert not [c for c in ran.log if "nextest run" in c]


@pytest.mark.parametrize(
    ("doc_tests", "missed", "status"),
    [(True, [], "0"), (False, [SURVIVOR], "2")],
    ids=["no survivor", "no package with doc tests"],
)
def test_no_doc_test_runs_for_nothing(
    planted: Planted, *, doc_tests: bool, missed: list[str], status: str
) -> None:
    """It takes a survivor, and a package that has a doc test to judge it.

    `cargo test --doc` fails on a package with no library, and that would
    read as the mutant caught.
    """
    planted.plant(
        package("alpha", str(planted.tree), doc_tests=doc_tests),
        result=outcomes(3, 3 - len(missed), len(missed)),
        missed=missed,
    )
    ran = planted.run_leg(PLANT_STATUS=status)
    assert ran.returncode == (0 if status == "0" else 1)
    assert not [c for c in ran.log if DOC_TESTS in c]
    assert f"{LABEL}: survived: {SURVIVOR}" in ran.stdout.splitlines() or not missed


def test_a_doc_test_run_that_selects_nothing_takes_no_survivor(
    planted: Planted,
) -> None:
    """The survivor's package has none, and another's do: it exits 0, empty."""
    root = str(planted.tree)
    planted.plant(
        package("alpha", root),
        package("beta", root, doc_tests=True),
        result=outcomes(3, 2, 1),
        missed=[SURVIVOR],
    )
    ran = planted.run_leg(PLANT_STATUS="2", PLANT_DOC_STATUS="0")
    assert ran.returncode == 1
    said = ran.stdout.splitlines()
    assert said[-5:] == [
        compiling(LABEL),
        measuring(LABEL),
        f"{LABEL}: survived: {SURVIVOR}",
        counted(LABEL, 3, 2, survived=1),
        limits(LABEL),
    ]
    doc_run = mutating(ran.log)[-1]
    assert doc_run.startswith(f"{RUN} {DOC_TESTS} ")
    assert doc_run.endswith(" --package beta --all-features")
    assert ran.stderr.splitlines()[1:] == RED


def test_a_run_that_stopped_part_way_meets_no_doc_test(planted: Planted) -> None:
    """It had listed a survivor by then, and judged nothing all the same."""
    planted.plant(
        package("alpha", str(planted.tree), doc_tests=True), missed=[SURVIVOR]
    )
    ran = planted.run_leg(PLANT_STATUS="70")
    assert ran.returncode == 1
    assert not [c for c in ran.log if DOC_TESTS in c]
    assert ran.stderr.splitlines() == [
        (
            f"{LABEL}: workspace: cargo mutants exited 70"
            " — nothing judged (a red baseline is exit 4)"
        ),
        *RED,
    ]


def test_an_extensions_survivor_meets_no_doc_test(planted: Planted) -> None:
    """`cargo test` has run them, under its one major (#3217)."""
    planted.plant(
        package("ext", str(planted.tree), default=["pg18"], doc_tests=True),
        result=outcomes(3, 2, 1),
        missed=[SURVIVOR],
    )
    ran = planted.run_leg(PLANT_STATUS="2")
    assert ran.returncode == 1
    assert [c for c in mutating(ran.log) if "--output" in c] == [
        f"{RUN} --package ext --features pg_test [-Iicu-pg18]"
    ]


def test_a_doc_test_run_that_judges_nothing_is_red(planted: Planted) -> None:
    """Named apart from the run it follows, whose survivor stands."""
    planted.plant(
        package("alpha", str(planted.tree), doc_tests=True),
        result=outcomes(3, 2, 1),
        missed=[SURVIVOR],
    )
    planted.files["doc-caught"].write_text(f"{SURVIVOR}\n")
    folder = planted.tmp / "summary"
    ran = planted.run_leg(
        PLANT_STATUS="2", PLANT_DOC_STATUS="4", MUTANTS_SUMMARY_DIR=str(folder)
    )
    assert ran.returncode == 1
    assert f"{LABEL}: survived: {SURVIVOR}" in ran.stdout.splitlines()
    assert ran.stderr.splitlines()[1:] == [
        (
            f"{LABEL}: workspace's doc tests: cargo mutants exited 4"
            " — nothing judged (a red baseline is exit 4)"
        ),
        *RED,
    ]
    assert not folder.exists()


# How the leg asks the compiler what it reads of the one crate most rows plant.
CHECK = "cargo check -p alpha@1.0.0 --all-targets --all-features --locked"
SERVICE = "src/service.rs:1:34: replace stop -> bool with true"


def test_a_survivor_in_a_file_the_build_did_not_read_is_not_built_here(
    planted: Planted,
) -> None:
    """The compiler read `lib.rs` alone: the other's mutant is not red (#3360)."""
    planted.plant(
        package("alpha", str(planted.tree)), result=outcomes(3, 2, 1), missed=[SERVICE]
    )
    folder = planted.tmp / "summary"
    ran = planted.run_leg(PLANT_STATUS="2", MUTANTS_SUMMARY_DIR=str(folder))
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines() == [
        f"{LABEL}: mutating workspace (3 mutants, 0 excluded)",
        compiling(LABEL),
        f"{LABEL}: not built here: {SERVICE}",
        counted(LABEL, 3, 2, not_built=1),
        limits(LABEL),
    ]
    assert (folder / "rust.tsv").read_text() == "1/1\t3\t2\t0\t0\twhole\n"
    # No survivor is left to ask a test about (#3907).
    assert covering(ran.log) == []


def test_a_survivor_in_a_file_the_build_read_stays_a_survivor(
    planted: Planted,
) -> None:
    """Beside one that was not built, each is counted as what it is."""
    planted.plant(
        package("alpha", str(planted.tree)),
        result=outcomes(4, 1, 3),
        missed=[SURVIVOR, SERVICE, NAMES[2]],
    )
    planted.files["lcov"].write_text(lcov("src/lib.rs", l12=3, l20=0))
    ran = planted.run_leg(PLANT_STATUS="2")
    assert ran.returncode == 1
    assert ran.stdout.splitlines()[1:-1] == [
        compiling(LABEL, 3),
        measuring(LABEL, 2),
        f"{LABEL}: survived: {SURVIVOR}",
        f"{LABEL}: not covered: {NAMES[2]} — add a test that runs this line",
        f"{LABEL}: not built here: {SERVICE}",
        counted(LABEL, 4, 1, survived=1, not_covered=1, not_built=1),
    ]


def test_a_survivor_in_a_binary_the_manifest_keeps_from_the_tests_stays(
    planted: Planted,
) -> None:
    """The check reads a `test = false` binary, which no test's build does."""
    survivor = "src/bin/tool.rs:3:5: replace run -> u32 with 0"
    planted.plant(
        package("alpha", str(planted.tree)), result=outcomes(3, 2, 1), missed=[survivor]
    )
    planted.files["checked"].write_text(dep_info("src/bin/tool.rs"))
    ran = planted.run_leg(PLANT_STATUS="2")
    assert ran.returncode == 1
    assert ran.stdout.splitlines()[3:-1] == [
        f"{LABEL}: survived: {survivor}",
        counted(LABEL, 3, 2, survived=1),
    ]


def test_each_plain_crate_is_checked_as_the_lint_compiles_it(planted: Planted) -> None:
    """A harness alone is given cargo-fuzz's flags, and no extension is asked."""
    root = str(planted.tree)
    planted.plant(
        package("alpha", root),
        package("alpha-fuzz", root, harness=True),
        package("ext", root, default=["pg18"]),
        result=outcomes(3, 2, 1),
        missed=[SURVIVOR],
    )
    ran = planted.run_leg(PLANT_STATUS="2")
    assert [c for c in ran.log if c.startswith("cargo check ")] == [
        f"cargo check -p {spec} --all-targets --all-features --locked"
        for spec in ("alpha@1.0.0", "alpha-fuzz@1.0.0")
    ]
    assert planted.files["flags"].read_text().splitlines() == [
        "alpha@1.0.0: ",
        "alpha-fuzz@1.0.0: --cfg fuzzing",
    ]


def test_every_feature_is_on_whatever_the_environment_names(planted: Planted) -> None:
    """CLIPPY_FEATURES, which once named the features, is not read (#4000)."""
    planted.plant(
        package("alpha", str(planted.tree)),
        result=outcomes(3, 2, 1),
        missed=[SURVIVOR],
    )
    ran = planted.run_leg(PLANT_STATUS="2", CLIPPY_FEATURES="--features one")
    assert [c for c in ran.log if c.startswith("cargo check ")] == [
        "cargo check -p alpha@1.0.0 --all-targets --all-features --locked"
    ]


@pytest.mark.parametrize(
    ("planting", "said"),
    [
        ({"PLANT_CHECK_STATUS": "101"}, f"{CHECK} exited 101"),
        (
            {"PLANT_CHECKED": os.devnull},
            "workspace: cargo left no dep-info of the files it built",
        ),
    ],
    ids=["it does not compile", "it names no file"],
)
def test_a_check_that_fails_takes_no_survivor_away(
    planted: Planted, planting: dict[str, str], said: str
) -> None:
    """What was built is not known, so a mutant in any file stands, unmeasured."""
    planted.plant(
        package("alpha", str(planted.tree)), result=outcomes(3, 2, 1), missed=[SERVICE]
    )
    ran = planted.run_leg(PLANT_STATUS="2", **planting)
    assert ran.returncode == 1
    assert f"{LABEL}: survived: {SERVICE}" in ran.stdout.splitlines()
    assert ran.stderr.splitlines() == [f"{LABEL}: {said}", *RED]
    assert covering(ran.log) == []


def test_a_file_is_the_same_by_any_spelling_of_its_path(planted: Planted) -> None:
    """A `#[path]` module keeps its `..` in one account and not the other."""
    planted.plant(
        package("alpha", str(planted.tree)), result=outcomes(3, 2, 1), missed=[SURVIVOR]
    )
    planted.files["checked"].write_text(dep_info("src/bin/../lib.rs"))
    (planted.tree / "src" / "bin").mkdir(parents=True)
    ran = planted.run_leg(PLANT_STATUS="2")
    assert ran.returncode == 1
    assert f"{LABEL}: survived: {SURVIVOR}" in ran.stdout.splitlines()


def test_a_path_with_a_blank_is_read_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Make's form escapes it; an absolute path is itself."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.d").write_text(dep_info("/else where/x.rs", "a b/src/lib.rs"))
    assert helper.sources_read(tmp_path) == {
        Path("/else where/x.rs"),
        tmp_path / "a b" / "src" / "lib.rs",
    }


def test_only_a_files_own_rule_names_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last file's colon ends the build's rule too, and a variable's its line."""
    monkeypatch.chdir(tmp_path)
    variable = "\n# env-dep:ENDS=x:\n"
    (tmp_path / "a.d").write_text(dep_info("src/a b:") + variable)
    assert helper.sources_read(tmp_path) == {tmp_path / "src" / "a b:"}


def test_a_relative_path_is_under_the_workspace_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every `.d` file under the build is read, whatever its depth."""
    root, build = tmp_path / "root", tmp_path / "build"
    (build / "debug" / "deps").mkdir(parents=True)
    root.mkdir()
    monkeypatch.chdir(root)
    (build / "debug" / "a.d").write_text(dep_info("src/a.rs"))
    (build / "debug" / "deps" / "b.d").write_text(dep_info("src/b.rs"))
    (build / "debug" / "deps" / "b.rs").write_text("src/c.rs:\n")
    assert helper.sources_read(build) == {root / "src" / "a.rs", root / "src" / "b.rs"}


def test_a_build_with_no_dep_info_names_nothing(tmp_path: Path) -> None:
    """No file is guessed at."""
    assert helper.sources_read(tmp_path) == set()


def test_an_extensions_survivor_is_never_measured(planted: Planted) -> None:
    """The measurement leaves extensions out, and the check does (#1656)."""
    planted.plant(
        package("ext", str(planted.tree), default=["pg18"]),
        result=outcomes(3, 2, 1),
        missed=[SURVIVOR],
    )
    planted.files["lcov"].write_text(lcov("src/lib.rs", l12=0))
    ran = planted.run_leg(PLANT_STATUS="2")
    assert ran.returncode == 1
    assert f"{LABEL}: survived: {SURVIVOR}" in ran.stdout.splitlines()
    assert covering(ran.log) == []
    assert not [c for c in ran.log if c.startswith("cargo check ")]


@pytest.mark.parametrize(
    ("planting", "said"),
    [
        ({"PLANT_TESTS_STATUS": "100"}, "exited 100"),
        ({"PLANT_UNMEASURED": "yes"}, "measured no Rust"),
    ],
    ids=["the tests fail", "nothing is measured"],
)
def test_a_failed_measurement_takes_no_survivor_away(
    planted: Planted, planting: dict[str, str], said: str
) -> None:
    """It is a finding beside the survivor, which stands.

    What was built was answered before it, so that answer stands too (#3907).
    """
    planted.plant(
        package("alpha", str(planted.tree)),
        result=outcomes(3, 1, 2),
        missed=[SURVIVOR, SERVICE],
    )
    ran = planted.run_leg(PLANT_STATUS="2", **planting)
    assert ran.returncode == 1
    assert ran.stdout.splitlines()[3:-1] == [
        f"{LABEL}: survived: {SURVIVOR}",
        f"{LABEL}: not built here: {SERVICE}",
        counted(LABEL, 3, 1, survived=1, not_built=1),
    ]
    assert ran.stderr.splitlines()[-1 - len(RED) :] == [
        f"{LABEL}: cargo nextest run --package alpha --all-features {said}",
        *RED,
    ]


def test_excluded_survivor_with_reason_is_counted_excluded(planted: Planted) -> None:
    """An exclude_re entry under a # reason: exit 0, counted excluded."""
    config = (
        "exclude_re = [\n"
        "  # the answer is a fixture constant no caller can observe\n"
        '  "replace answer -> u32",\n'
        "]\n"
    )
    kept = [n for n in NAMES if n != SURVIVOR]
    planted.plant(
        package("alpha", str(planted.tree)),
        config=config,
        listed=kept,
        result=outcomes(2, 2, 0),
    )
    ran = planted.run_leg()
    assert ran.returncode == 0, ran.stderr
    want = [
        f"{LABEL}: mutating workspace (2 mutants, 1 excluded)",
        counted(LABEL, 2, 2, excluded=1),
        limits(LABEL),
    ]
    assert ran.stdout.splitlines() == want


def test_timeout_counts_as_killed(planted: Planted) -> None:
    """Exit 3 (timeouts) is a result: a hung suite noticed the mutant."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 2, 0, 1))
    ran = planted.run_leg(PLANT_STATUS="3")
    assert ran.returncode == 0, ran.stderr
    assert counted(LABEL, 3, 3) in ran.stdout.splitlines()


def test_red_baseline_judges_nothing(planted: Planted) -> None:
    """Exit 4 (the unmutated suite failed) is red, never a clean zero."""
    planted.plant(package("alpha", str(planted.tree)))
    ran = planted.run_leg(PLANT_STATUS="4")
    assert ran.returncode == 1
    want = [
        (
            f"{LABEL}: workspace: cargo mutants exited 4"
            " — nothing judged (a red baseline is exit 4)"
        ),
        *RED,
    ]
    assert ran.stderr.splitlines() == want


def test_no_outcomes_json_is_red_by_name(planted: Planted) -> None:
    """A judged status with no outcomes.json is not judged, never zero."""
    planted.plant(package("alpha", str(planted.tree)))
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [f"{LABEL}: workspace: cargo mutants wrote no outcomes.json", *RED]
    assert ran.stderr.splitlines() == want


def test_an_outcomes_json_that_does_not_decode_is_red_by_name(planted: Planted) -> None:
    """A document decoded's loader refuses is not judged, never a crash."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    planted.files["outcomes.json"].write_text('{"missed": 0, "missed": 1}')
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [f'{LABEL}: workspace: outcomes.json: duplicate key "missed"', *RED]
    assert ran.stderr.splitlines() == want


def test_a_count_outcomes_json_does_not_state_is_red_by_name(planted: Planted) -> None:
    """No `timeout` in outcomes.json: not judged, never read as zero."""
    result = outcomes(3, 3, 0)
    del result["timeout"]
    planted.plant(package("alpha", str(planted.tree)), result=result)
    ran = planted.run_leg(MUTANTS_SUMMARY_DIR=str(planted.tmp / "summary"))
    assert ran.returncode == 1
    want = [f"{LABEL}: workspace: outcomes.json states no timeout", *RED]
    assert ran.stderr.splitlines() == want
    assert counted(LABEL, 0, 0) in ran.stdout.splitlines()
    assert not (planted.tmp / "summary" / "rust.tsv").exists()


def test_exclude_re_without_reason_is_red_by_name(planted: Planted) -> None:
    """An entry with no # line above it: red, by line and entry."""
    config = (
        "exclude_re = [\n"
        "  # the banner is cosmetic\n"
        '  "replace banner",\n'
        '  "replace answer -> u32",\n'
        "]\n"
    )
    planted.plant(package("alpha", str(planted.tree)), config=config)
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [
        (
            f"{LABEL}: {CONFIG}:4: exclude_re entry"
            ' "replace answer -> u32" has no # reason line above it'
        ),
        REASON,
    ]
    assert ran.stderr.splitlines() == want
    assert ran.log == []


def test_an_unexplained_exclusion_is_one_refusal_each(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`reasons` raises each entry as a refusal: its words, the leg, status 1."""
    (tmp_path / ".cargo").mkdir()
    (tmp_path / CONFIG).write_text('exclude_globs = [\n  "a.rs",\n  "b.rs",\n]\n')
    monkeypatch.chdir(tmp_path)
    with pytest.RaisesGroup(
        unexplained(2, "a.rs"),
        unexplained(3, "b.rs"),
        match=r"^an exclusion is unexplained$",
    ):
        helper.reasons()


def unexplained(line: int, entry: str) -> pytest.RaisesExc[findings.RefusedError]:
    """Expect one entry's refusal: its words, the leg's subject, status 1.

    Returns:
        The matcher.

    """
    words = (
        f'{CONFIG}:{line}: exclude_globs entry "{entry}" has no # reason line above it'
    )
    return pytest.RaisesExc(
        findings.RefusedError,
        check=lambda r: (str(r), r.subject, r.status) == (words, "rust", 1),
    )


def test_exclude_globs_needs_a_reason_too(planted: Planted) -> None:
    """A whole-file exclusion is an exclusion: the same rule."""
    config = 'exclude_globs = [\n  "src/generated.rs",\n]\n'
    planted.plant(package("alpha", str(planted.tree)), config=config)
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [
        (
            f"{LABEL}: {CONFIG}:2: exclude_globs entry"
            ' "src/generated.rs" has no # reason line above it'
        ),
        REASON,
    ]
    assert ran.stderr.splitlines() == want


def test_entry_on_the_opening_line_is_red(planted: Planted) -> None:
    """`exclude_re = ["x"]` leaves nowhere to write the reason."""
    config = '# cosmetic\nexclude_re = ["replace banner"]\n'
    planted.plant(package("alpha", str(planted.tree)), config=config)
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [
        (
            f"{LABEL}: {CONFIG}:2: exclude_re entry"
            " an entry on the opening line has no # reason line above it"
        ),
        REASON,
    ]
    assert ran.stderr.splitlines() == want


def test_a_pinned_exclude_re_entry_is_red_by_name(planted: Planted) -> None:
    """`:line:col:` in an entry: record it at its site instead."""
    config = (
        "exclude_re = [\n"
        "  # a and b are one value\n"
        '  "src/lib\\\\.rs:20:9: replace == with !=",\n'
        "]\n"
    )
    planted.plant(package("alpha", str(planted.tree)), config=config)
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [
        (
            f"{LABEL}: {CONFIG}:3: exclude_re entry"
            ' "src/lib\\\\.rs:20:9: replace == with !=" pins a line and column'
        ),
        (
            "  record the mutant at its site instead, on its line or"
            f" the line above: {SPELLING}"
        ),
    ]
    assert ran.stderr.splitlines() == want
    assert ran.log == []


def test_an_unpinned_exclude_re_entry_with_its_reason_is_accepted(
    planted: Planted,
) -> None:
    """A rule that is not a site stays in the config; [0-9]+ is no position."""
    config = (
        "exclude_re = [\n"
        "  # pgrx's generated test shims are not the extension's code\n"
        '  "tests::",\n'
        "  # every banner is cosmetic\n"
        '  "src/lib\\\\.rs:[0-9]+:[0-9]+: replace banner",\n'
        "]\n"
    )
    planted.plant(
        package("alpha", str(planted.tree)), config=config, result=outcomes(3, 3, 0)
    )
    ran = planted.run_leg()
    assert ran.returncode == 0, ran.stderr
    assert not ran.stderr


def test_mutants_skip_attribute_is_refused(planted: Planted) -> None:
    """#[mutants::skip] is an exclusion with nowhere for the reason."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    planted.track("alpha/src/lib.rs", "#[mutants::skip]\nfn f() {}\n")
    planted.track("vendor/dep/src/lib.rs", "#[mutants::skip]\nfn g() {}\n")
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [
        f"{LABEL}: #[mutants::skip] in the tree:",
        "  alpha/src/lib.rs:1:#[mutants::skip]",
        (f"  record an equivalent mutant at its site instead: {SPELLING}"),
    ]
    assert ran.stderr.splitlines() == want
    assert ran.log == []


def test_a_skip_is_named_at_its_own_line(planted: Planted) -> None:
    """The line is counted in the file's lines, never in its words."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    planted.track("alpha/src/lib.rs", "fn e() {}\n\n#[mutants::skip]\nfn f() {}\n")
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [
        f"{LABEL}: #[mutants::skip] in the tree:",
        "  alpha/src/lib.rs:3:#[mutants::skip]",
        (f"  record an equivalent mutant at its site instead: {SPELLING}"),
    ]
    assert ran.stderr.splitlines() == want


def test_the_summary_directory_is_made_with_its_parents(planted: Planted) -> None:
    """A summary directory whose parent is not there yet is made whole."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    planted.default = "18"
    folder = planted.tmp / "summaries" / "shard-1"
    ran = planted.run_leg(MUTANTS_SUMMARY_DIR=str(folder))
    assert ran.returncode == 0, ran.stderr
    assert (folder / "rust.tsv").read_text() == "1/1\t3\t3\t0\t0\twhole\n"


def source(**lines: str) -> str:
    """Write a 24-line Rust file with the named lines planted (`l20=...`).

    Returns:
        The file's text: `fn line_N() {}` on every line not planted.

    """
    return "".join(
        lines.get(f"l{n}", f"fn line_{n}() {{}}") + "\n" for n in range(1, 25)
    )


def test_the_leg_end_to_end_derives_counts_and_holds_its_records(
    planted: Planted,
) -> None:
    """One run, two records: the sound one excludes, the stale one reds.

    The config excludes nothing and the unconfigured listing names
    three mutants, so the one excluded is the record's (test_clean,
    on the same planting, is 0). Every cut listing and the run carry
    exactly the records' derived patterns; the stale record is named
    by its file and line. A record under `vendor/` is not read.
    """
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(2, 2, 0))
    text = source(
        l3=f"    {MARK} delete !: the flag is always set",
        l19=f"    {MARK} {EQUAL}: a and b are one value",
    )
    planted.track("src/lib.rs", text)
    planted.track("vendor/dep/src/lib.rs", f"{MARK} delete !: theirs\n")
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [
        f"{LABEL}: mutating workspace (2 mutants, 1 excluded)",
        counted(LABEL, 2, 2, excluded=1),
        limits(LABEL),
    ]
    assert ran.stdout.splitlines() == want
    want = [
        (
            f"{LABEL}: src/lib.rs:3: {MARK} delete ! is stale:"
            " no such mutant at line 4 — delete it"
        ),
        *RED,
    ]
    assert ran.stderr.splitlines() == want
    stale = r"^src/lib\.rs:4:[0-9]+: delete !( in .*)?$"
    derived = f"--exclude-re {stale} --exclude-re {DERIVED}"
    want = [
        METADATA,
        "cargo mutants --list --no-config --package alpha --all-features",
        f"cargo mutants --list {derived} --package alpha --all-features",
        f"{RUN} {NEXTEST} {derived} --package alpha --all-features",
    ]
    assert calls(ran.log) == want


def test_a_malformed_record_is_red_before_anything_runs(planted: Planted) -> None:
    """A record with no reason: named, with the form, and nothing built."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    planted.track("src/lib.rs", source(l19=f"    {MARK} {EQUAL}:"))
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [f"{LABEL}: src/lib.rs:19: {MARK} {EQUAL} gives no reason", FORM]
    assert ran.stderr.splitlines() == want
    assert ran.log == []


def test_a_record_with_no_mutation_text_is_red_by_file_and_line(
    planted: Planted,
) -> None:
    """A reason with nothing before it: nothing to match, no pattern."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    planted.track("src/lib.rs", source(l19=f"    {MARK} : one value"))
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [f"{LABEL}: src/lib.rs:19: {MARK} names no mutation", FORM]
    assert ran.stderr.splitlines() == want


def test_every_malformed_record_is_one_refusal_each() -> None:
    """`sound` raises each record that explains nothing, in one group."""
    text = f"{MARK} {EQUAL}:\n{MARK} : one value\n"
    with pytest.RaisesGroup(
        pytest.RaisesExc(findings.RefusedError, match=r" gives no reason$"),
        pytest.RaisesExc(findings.RefusedError, match=r" names no mutation$"),
        match=r"^a site record is malformed$",
    ):
        helper.sound(helper.records_in("src/lib.rs", text))


def isolated(planted: Planted, *names: str) -> str:
    """Make a PATH holding only mise and the named stubs.

    Returns:
        The directory, as a PATH.

    """
    alone = planted.tmp / "alone"
    path = support.git_only(alone)
    for name in ("mise", *names):
        (alone / name).symlink_to(planted.bins / name)
    return path


def test_a_missing_cargo_is_red_by_name(planted: Planted) -> None:
    """Adopted with no cargo pinned: refused, naming it."""
    planted.plant(package("alpha", str(planted.tree)))
    ran = planted.run_leg(PATH=isolated(planted, "cargo-mutants"))
    assert ran.returncode == 1
    assert ran.stderr == standins.refused("audit:mutants", "cargo")
    assert ran.log == []


@pytest.mark.parametrize("filed", [True, False], ids=["filed", "no file"])
def test_a_missing_cargo_mutants_is_red_with_its_install(
    planted: Planted, *, filed: bool
) -> None:
    """The install that brings it, and mise.rust.toml alone where it is lacking."""
    planted.plant(package("alpha", str(planted.tree)))
    if filed:
        (planted.tree / "mise.rust.toml").touch()
        planted.git("add", "mise.rust.toml")
    ran = planted.run_leg(PATH=isolated(planted, "cargo"))
    assert ran.returncode == 1
    want = [
        f"{LABEL}: cargo-mutants missing — the belt pins it lazy; install it by name:",
        "    MISE_ENV=rust mise install cargo:cargo-mutants",
        *([] if filed else [f"  {support.lacks('rust')}"]),
    ]
    assert ran.stderr.splitlines() == want
    assert ran.log == []


def test_a_failing_cargo_metadata_stops_the_leg(planted: Planted) -> None:
    """Cargo's status, its argv's refusal; nothing is listed or judged."""
    planted.plant(package("alpha", str(planted.tree)))
    ran = planted.run_leg(PLANT_METADATA_STATUS="101")
    assert (ran.returncode, ran.stdout) == (support.CARGO_FAILED, "")
    want = f"{TASK}: {support.METADATA} exited {support.CARGO_FAILED}\n"
    assert ran.stderr == want
    assert calls(ran.log) == [METADATA]


def test_metadata_that_is_not_json_is_refused(planted: Planted) -> None:
    """Not JSON: the read's refusal and 1, for the launcher (#2444, #2690)."""
    planted.plant(package("alpha", str(planted.tree)))
    planted.files["metadata.json"].write_text("{")
    ran = planted.run_leg()
    with pytest.raises(decoded.UndecodableError) as loader:
        decoded.load_json(b"{")
    assert (ran.returncode, ran.stdout) == (1, "")
    assert ran.stderr == (
        f"{TASK}: cargo metadata did not give JSON\n  {loader.value}\n"
    )
    assert calls(ran.log) == [METADATA]


def test_metadata_naming_no_workspace_is_refused(planted: Planted) -> None:
    """Not an object never reads as an empty workspace (#2444)."""
    planted.plant(package("alpha", str(planted.tree)))
    planted.files["metadata.json"].write_text("[]")
    ran = planted.run_leg()
    assert (ran.returncode, ran.stdout) == (1, "")
    assert ran.stderr == f"{TASK}: cargo metadata is not a JSON object\n"
    assert calls(ran.log) == [METADATA]


def test_a_workspace_with_no_crate_is_red_by_name(planted: Planted) -> None:
    """Adopted, and nothing to mutate: never a green run of nothing."""
    planted.plant()
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [f"{LABEL}: {CONFIG} tracked but no crate in the workspace"]
    assert ran.stderr.splitlines() == want
    assert calls(ran.log) == [METADATA]


def test_a_failing_listing_stops_the_leg(planted: Planted) -> None:
    """cargo-mutants' own words, then its argv's refusal; nothing runs after."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    ran = planted.run_leg(PLANT_LIST_STATUS="1")
    listed = "cargo mutants --list --no-config --package alpha --all-features"
    assert (ran.returncode, ran.stdout) == (1, "")
    assert ran.stderr == f"{LABEL}: {listed} exited 1\n"
    assert calls(ran.log) == [METADATA, listed]


def test_a_listing_that_is_not_utf8_stops_the_leg(planted: Planted) -> None:
    """The belt's refusal of bytes that are no text, never a traceback (#3660)."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    planted.files["all"].write_bytes(b"src/caf\xe9.rs:1:1: delete !\n")
    ran = planted.run_leg()
    assert (ran.returncode, ran.stdout) == (1, "")
    assert ran.stderr == "audit:mutants: not UTF-8: byte 7 cannot be decoded\n"


def test_a_host_that_is_not_utf8_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The compiler's answer is read as the listing's is (#3660)."""
    rustc = tmp_path / "rustc"
    rustc.write_text("#!/bin/sh\nprintf '\\377\\n'\n")
    rustc.chmod(0o755)
    monkeypatch.setattr(pinned, "toolchain", lambda _: str(rustc))
    with pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "):
        helper.host()


def test_pgrx_crate_runs_under_its_default_major(planted: Planted) -> None:
    """Every member mutated; the extension under pg18 with pg_test."""
    root = str(planted.tree)
    planted.plant(
        package("alpha", root),
        package("ext", root, default=["pg18"]),
        result=outcomes(3, 3, 0),
    )
    planted.default = "18"
    ran = planted.run_leg()
    assert ran.returncode == 0, ran.stderr
    want = [
        f"{LABEL}: mutating workspace (3 mutants, 0 excluded)",
        (f"{LABEL}: ext is a pgrx extension, mutated under its default major, pg18"),
        f"{LABEL}: mutating ext-pg18 (3 mutants, 0 excluded)",
        counted(LABEL, 6, 6),
        limits(LABEL),
    ]
    assert ran.stdout.splitlines() == want
    pg18 = " [-Iicu-pg18]"
    want = [
        METADATA,
        # Provisioned once, before the workspace run, which compiles
        # at the default major it names (#1940).
        "provision",
        "major 18",
        f"cargo mutants --list --no-config --package alpha --all-features{pg18}",
        f"cargo mutants --list --package alpha --all-features{pg18}",
        f"{RUN} {NEXTEST} --package alpha --all-features{pg18}",
        "major 18",
        f"cargo mutants --list --no-config --package ext --features pg_test{pg18}",
        f"cargo mutants --list --package ext --features pg_test{pg18}",
        f"{RUN} --package ext --features pg_test{pg18}",
    ]
    assert calls(ran.log) == want


def test_each_run_compiles_with_its_own_majors_variables(planted: Planted) -> None:
    """No run's major reaches another run, or the leg's own environment.

    The workspace compiles at the default `provision` names, the
    extension at its own; each run's ICU mark is its own (#1774).
    """
    root = str(planted.tree)
    planted.plant(
        package("alpha", root),
        package("ext", root, default=["pg18"]),
        result=outcomes(3, 3, 0),
    )
    planted.default = "17"
    ran = planted.run_leg()
    assert ran.returncode == 0, ran.stderr
    runs = [c for c in calls(ran.log) if c.startswith("cargo mutants --output")]
    want = [
        f"{RUN} {NEXTEST} --package alpha --all-features [-Iicu-pg17]",
        f"{RUN} --package ext --features pg_test [-Iicu-pg18]",
    ]
    assert runs == want
    assert ICU not in os.environ


def test_a_plain_run_starts_its_slow_tests_last(planted: Planted) -> None:
    """The regression: a mutant does not wait for a slow test (#3249).

    nextest is handed the file each test program is, there and empty when
    the tool starts. The doc tests' run takes none, being `cargo test`. And
    nextest is told in neither to kill the tests still running, which would
    end `belt limited` before it cleans up after them.
    """
    planted.plant(
        package("alpha", str(planted.tree), doc_tests=True),
        result=outcomes(3, 2, 1),
        missed=[SURVIVOR],
    )
    ran = planted.run_leg(PLANT_STATUS="2")
    first, second = (c for c in ran.log if c.startswith("cargo mutants --output "))
    order = str(Path(first.split(" ")[3], "limits", "order.toml"))
    assert "--max-fail" not in first
    assert f"--cargo-test-arg=--tool-config-file=belt:{order}" in first.split(" ")
    assert runner_words([first])[-2:] == ["--order", order]
    assert planted.files["order"].read_text() == ""
    assert DOC_TESTS in second
    for word in ("--max-fail", "--tool-config-file", "--order"):
        assert word not in second


def test_an_extensions_run_takes_no_order(planted: Planted) -> None:
    """`cargo test`, which judges it, has none to give (#3249)."""
    planted.plant(
        package("ext", str(planted.tree), default=["pg18"]), result=outcomes(3, 3, 0)
    )
    ran = planted.run_leg()
    assert ran.returncode == 0, ran.stderr
    (run,) = (c for c in ran.log if c.startswith("cargo mutants --output "))
    kept = Path(run.split(" ")[3], "limits")
    assert runner_words([run]) == [*under_the_cap(kept), "--limits", str(kept)]
    for word in ("--max-fail", "--tool-config-file", "--order"):
        assert word not in run
    assert not planted.files["order"].exists()


def test_a_run_builds_as_the_leg_says_under_ci(planted: Planted) -> None:
    """Incremental, with no debug information, and keeping no failing case.

    Whatever the caller says: CI turns the first off (#2990), a mutant's
    symbols are never read (#3249), and a case proptest kept would judge the
    next mutant (#3374).
    """
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    planted.commit()
    ran = planted.run_leg(CI="true", **CALLERS)
    assert ran.returncode == 0, ran.stderr
    assert planted.files["building"].read_text().splitlines() == [BUILDING]


def test_an_extensions_run_builds_as_the_leg_says_at_its_major(
    planted: Planted,
) -> None:
    """Each run is told so beside its own major's variables (#2990, #3249)."""
    root = str(planted.tree)
    planted.plant(
        package("alpha", root),
        package("ext", root, default=["pg18"]),
        result=outcomes(3, 3, 0),
    )
    planted.default = "17"
    planted.commit()
    ran = planted.run_leg(CI="true", **CALLERS)
    assert ran.returncode == 0, ran.stderr
    want = [f"{BUILDING} [-Iicu-pg17]", f"{BUILDING} [-Iicu-pg18]"]
    assert planted.files["building"].read_text().splitlines() == want


def test_both_runs_keep_no_failing_case_and_the_measurement_is_the_callers(
    planted: Planted,
) -> None:
    """The unmutated tests that say which lines run are no mutation run (#3374)."""
    planted.plant(
        package("alpha", str(planted.tree), doc_tests=True),
        result=outcomes(3, 2, 1),
        missed=[SURVIVOR],
    )
    planted.commit()
    ran = planted.run_leg(CI="true", PLANT_STATUS="2", **CALLERS)
    assert f"{LABEL}: survived: {SURVIVOR}" in ran.stdout.splitlines()
    assert planted.files["building"].read_text().splitlines() == [BUILDING, BUILDING]
    assert planted.files["persistence"].read_text() == "0\n"
    given = Path(f"{planted.files['built']}.git").read_text().splitlines()
    assert given == [*NO_REPOSITORY.values()]


def test_the_measurement_builds_no_debug_information(planted: Planted) -> None:
    """Neither its tests nor its check of every target, over the caller's (#3399)."""
    planted.plant(
        package("alpha", str(planted.tree)), result=outcomes(3, 2, 1), missed=[SURVIVOR]
    )
    ran = planted.run_leg(PLANT_STATUS="2", **CALLERS)
    assert f"{LABEL}: survived: {SURVIVOR}" in ran.stdout.splitlines()
    built = planted.files["debug"].read_text()
    assert built == "check none none\nnextest none none\n"


def test_a_runner_mutates_the_checkout_itself(planted: Planted) -> None:
    """With CI set the run alone is in place, and a clean one is green (#3158)."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    planted.commit()
    ran = planted.run_leg(CI="true")
    assert (ran.returncode, ran.stderr) == (0, "")
    assert calls(ran.log) == [
        METADATA,
        "cargo mutants --list --no-config --package alpha --all-features",
        "cargo mutants --list --package alpha --all-features",
        f"{RUN} --in-place {NEXTEST} --package alpha --all-features",
    ]


def test_a_runner_refuses_a_tree_with_uncommitted_changes(planted: Planted) -> None:
    """Each changed tracked file by name, before any crate is read (#3158)."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    planted.commit()
    (planted.tree / "Cargo.toml").write_text("[workspace]\nmembers = []\n")
    (planted.tree / "untracked").touch()
    ran = planted.run_leg(CI="true")
    assert (ran.returncode, ran.log) == (1, [])
    assert ran.stderr.splitlines() == [
        f"{LABEL}: uncommitted:  M Cargo.toml",
        "  the leg runs on a clean tree only: commit the change, or restore it",
    ]


def test_the_changes_of_a_tree_in_place_are_one_group(planted: Planted) -> None:
    """What the run left, then what the next run finds uncommitted (#3158)."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    planted.commit()
    planted.enter(CI="true", PLANT_LEFT="Cargo.toml")
    with pytest.RaisesGroup(
        pytest.RaisesExc(findings.RefusedError, match=r"^left changed after the run: "),
        match=f"^{LABEL}$",
    ):
        helper.main([])
    with pytest.RaisesGroup(
        pytest.RaisesExc(findings.RefusedError, match=r"^uncommitted: "),
        match=r"^the tree is not clean$",
    ):
        helper.main([])


def test_a_clone_is_judged_with_its_uncommitted_changes(planted: Planted) -> None:
    """With CI unset the tool works in its copy: nothing is held (#3158)."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(3, 3, 0))
    planted.commit()
    ran = planted.run_leg(PLANT_LEFT="Cargo.toml")
    assert (ran.returncode, ran.stderr) == (0, "")
    assert (planted.tree / "Cargo.toml").read_text().endswith("// left\n")


# What a run that left Cargo.toml changed is refused with.
LEFT = [
    f"{LABEL}: left changed after the run:  M Cargo.toml",
    (
        "  a tracked file changed while cargo-mutants ran in place, by the tool"
        " or by a test; restore it with git"
    ),
]


def test_a_run_that_leaves_the_tree_changed_still_says_its_verdict(
    planted: Planted,
) -> None:
    """The regression: its survivor and its counts, beside the tree (#3374).

    Nothing is built of the changed tree: not the doc tests' run, not the
    extension's, whose exclusions still count, and no measurement. The shard
    did not judge all it was given, so it writes no summary.
    """
    root = str(planted.tree)
    planted.plant(
        package("alpha", root, doc_tests=True),
        package("ext", root, default=["pg18"]),
        result=outcomes(3, 2, 1),
        missed=[SURVIVOR],
    )
    planted.files["extension"].write_text(f"{SURVIVOR}\n")
    planted.default = "18"
    planted.commit()
    folder = planted.tmp / "summary"
    ran = planted.run_leg(
        CI="true",
        PLANT_STATUS="2",
        PLANT_LEFT="Cargo.toml",
        MUTANTS_SUMMARY_DIR=str(folder),
    )
    assert ran.returncode == 1
    assert ran.stdout.splitlines() == [
        f"{LABEL}: mutating workspace (3 mutants, 0 excluded)",
        f"{LABEL}: ext is a pgrx extension, mutated under its default major, pg18",
        f"{LABEL}: mutating ext-pg18 (1 mutants, 2 excluded)",
        f"{LABEL}: survived: {SURVIVOR}",
        counted(LABEL, 3, 2, survived=1, excluded=2),
        limits(LABEL),
    ]
    stopped = "not started — the tree is no longer the commit"
    assert ran.stderr.splitlines() == [
        *LEFT,
        f"{LABEL}: workspace's doc tests: {stopped}",
        f"{LABEL}: ext-pg18: {stopped}",
        *RED,
    ]
    assert sum(c.startswith("cargo mutants --output") for c in ran.log) == 1
    assert not [c for c in ran.log if c.startswith("cargo nextest")]
    assert not folder.exists()


def test_a_shard_that_judged_all_before_the_tree_changed_is_summed(
    planted: Planted,
) -> None:
    """Red for the tree alone: the extension held no mutant to start for."""
    root = str(planted.tree)
    planted.plant(
        package("alpha", root),
        package("ext", root, default=["pg18"]),
        result=outcomes(3, 3, 0),
    )
    planted.files["extension"].write_text("")
    planted.default = "18"
    planted.commit()
    folder = planted.tmp / "summary"
    ran = planted.run_leg(
        CI="true", PLANT_LEFT="Cargo.toml", MUTANTS_SUMMARY_DIR=str(folder)
    )
    assert (ran.returncode, ran.stderr.splitlines()) == (1, LEFT)
    assert (folder / "rust.tsv").read_text() == "1/1\t3\t3\t0\t3\twhole\n"


def test_pgrx_crate_without_a_single_default_major_is_red(planted: Planted) -> None:
    """No pgNN in `default`: red by name, never a guessed major."""
    planted.plant(package("ext", str(planted.tree), default=[]))
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [
        (
            f"{LABEL}: ext: a pgrx extension whose default features name"
            " no single pgNN — it is mutated under its default major"
        ),
        *RED,
    ]
    assert ran.stderr.splitlines() == want
    mutated = [c for c in ran.log if "--package ext" in c]
    assert mutated == []


def test_metadata_whose_defaults_cannot_be_read_stops_the_leg(
    planted: Planted,
) -> None:
    """A `default` that is not a list: named where it is, nothing run after."""
    ext = package("ext", str(planted.tree), default=["pg18"])
    ext["features"] = {"default": "pg18", "pg18": ["pgrx/pg18"]}
    planted.plant(ext)
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [f"{LABEL}: cargo metadata: packages[0].features.default is not a list"]
    assert ran.stderr.splitlines() == want
    assert calls(ran.log) == [METADATA, "provision"]


def test_failed_provisioning_is_red(planted: Planted) -> None:
    """No Postgres: the extension is red, never skipped."""
    planted.plant(package("ext", str(planted.tree), default=["pg18"]))
    planted.provisioned = False
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [
        f"{TASK}: {PLANTED}",
        f"{LABEL}: ext at pg18: no Postgres could be provisioned",
        *RED,
    ]
    assert ran.stderr.splitlines() == want


def test_missing_icu_headers_are_red(planted: Planted) -> None:
    """No ICU headers for the default major: red by name, never mutated."""
    planted.plant(package("ext", str(planted.tree), default=["pg18"]))
    planted.unpinned = {"18"}
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [
        f"{TASK}: {PLANTED}",
        f"{LABEL}: ext at pg18: no ICU headers for it are pinned (above)",
        *RED,
    ]
    assert ran.stderr.splitlines() == want
    mutated = [c for c in ran.log if c.startswith("cargo mutants")]
    assert mutated == []


def test_missing_icu_headers_for_the_workspace_run_are_red(planted: Planted) -> None:
    """The workspace's default major unpinned: it is red, the extension runs."""
    root = str(planted.tree)
    planted.plant(
        package("alpha", root),
        package("ext", root, default=["pg18"]),
        result=outcomes(3, 3, 0),
    )
    planted.default = "17"
    planted.unpinned = {"17"}
    ran = planted.run_leg()
    assert ran.returncode == 1
    want = [
        f"{TASK}: {PLANTED}",
        f"{LABEL}: workspace at pg17: no ICU headers for it are pinned (above)",
        *RED,
    ]
    assert ran.stderr.splitlines() == want
    assert not [c for c in ran.log if "--package alpha" in c]
    assert [c for c in ran.log if "--package ext" in c]


def test_a_major_that_cannot_be_provisioned_stops_the_leg(planted: Planted) -> None:
    """compile_env refusing: its words are its one finding, nothing runs after."""
    planted.default = "18"

    def refused(_major: str, _env: Mapping[str, str]) -> dict[str, str]:
        raise findings.RefusedError(PLANTED)

    planted.monkeypatch.setattr(planted, "compile_env", refused)
    planted.plant(
        package("alpha", str(planted.tree)),
        package("ext", str(planted.tree), default=["pg18"]),
        result=outcomes(3, 3, 0),
    )
    ran = planted.run_leg()
    assert ran.returncode == 1
    assert ran.stderr == f"{TASK}: {PLANTED}\n"
    assert not [c for c in ran.log if c.startswith("cargo mutants")]


class Shards(Planted):
    """One shard of repo-mutants.yml's matrix: MUTANTS_SHARD=k/n."""

    def summary(self) -> str:
        """Read the counts the leg wrote for the totals job.

        Returns:
            rust.tsv's text.

        """
        return (self.tmp / "summary" / "rust.tsv").read_text()

    def shard_env(self, shard: str) -> dict[str, str]:
        """Spell the environment the matrix job gives the leg.

        Returns:
            MUTANTS_SHARD and a fresh MUTANTS_SUMMARY_DIR.

        """
        (self.tmp / "summary").mkdir(exist_ok=True)
        return {
            "MUTANTS_SHARD": shard,
            "MUTANTS_SUMMARY_DIR": str(self.tmp / "summary"),
        }


@pytest.fixture
def shards(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Shards:
    """Give each row its own Shards.

    Returns:
        The row's Shards.

    """
    return Shards(tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd, store=store)


def test_shard_runs_its_round_robin_share_and_reports_its_counts(
    shards: Shards,
) -> None:
    """The first shard, 1/4, is cargo-mutants' 0/4; the summary names 1/4."""
    shards.plant(
        package("alpha", str(shards.tree)),
        shard=NAMES[:2],
        result=outcomes(2, 1, 1),
        missed=[SURVIVOR],
    )
    ran = shards.run_leg(PLANT_STATUS="2", **shards.shard_env("1/4"))
    assert ran.returncode == 1
    want = [
        f"{LABEL}: mutating workspace, shard 1/4 (2 mutants, 0 excluded)",
        compiling(LABEL),
        measuring(LABEL),
        f"{LABEL}: survived: {SURVIVOR}",
        counted(f"{LABEL}: shard 1/4", 2, 1, survived=1),
        limits(LABEL),
    ]
    assert ran.stdout.splitlines() == want
    want = [
        "cargo mutants --list --no-config --package alpha --all-features",
        "cargo mutants --list --package alpha --all-features",
        (f"cargo mutants --list --shard 0/4 --sharding round-robin {ALPHA}"),
        (f"{RUN} {NEXTEST} --shard 0/4 --sharding round-robin {ALPHA}"),
    ]
    assert mutating(ran.log) == want
    assert shards.summary() == "1/4\t2\t1\t1\t0\twhole\n"


def test_empty_shard_is_green_by_name(shards: Shards) -> None:
    """Measured: an empty shard exits 0 and writes no outcomes.json.

    It is the last shard, 4/4, which cargo-mutants is handed as 3/4.
    """
    shards.plant(package("alpha", str(shards.tree)), shard=[])
    ran = shards.run_leg(**shards.shard_env("4/4"))
    assert ran.returncode == 0, ran.stderr
    want = [
        f"{LABEL}: mutating workspace, shard 4/4 (0 mutants, 0 excluded)",
        (f"{LABEL}: workspace, shard 4/4: no mutants in this shard, nothing to run"),
        counted(f"{LABEL}: shard 4/4", 0, 0),
        limits(LABEL),
    ]
    assert ran.stdout.splitlines() == want
    assert (
        f"cargo mutants --list --shard 3/4 --sharding round-robin {ALPHA}"
    ) in calls(ran.log)
    assert not [c for c in calls(ran.log) if c.startswith("cargo mutants --output")]
    assert shards.summary() == "4/4\t0\t0\t0\t0\twhole\n"


def test_excluded_is_the_whole_population(shards: Shards) -> None:
    """Every shard reports the same excluded figure; totals take it once."""
    kept = [n for n in NAMES if n != SURVIVOR]
    config = 'exclude_re = [\n  # fixture constant\n  "replace answer",\n]\n'
    shards.plant(
        package("alpha", str(shards.tree)),
        config=config,
        listed=kept,
        shard=kept[:1],
        result=outcomes(1, 1, 0),
    )
    ran = shards.run_leg(**shards.shard_env("2/4"))
    assert ran.returncode == 0, ran.stderr
    assert shards.summary() == "2/4\t1\t1\t0\t1\twhole\n"


def test_unadopted_shard_writes_skipped(shards: Shards) -> None:
    """No config: skipped by name, and the totals are told so."""
    shards.track("Cargo.toml", "[workspace]\n")
    ran = shards.run_leg(**shards.shard_env("2/4"))
    assert ran.returncode == 0, ran.stderr
    assert shards.summary() == "2/4\tskipped\n"


def test_red_run_writes_no_counts(shards: Shards) -> None:
    """A run that judged nothing reports nothing; the totals name it."""
    shards.plant(package("alpha", str(shards.tree)), shard=NAMES[:1])
    ran = shards.run_leg(PLANT_STATUS="4", **shards.shard_env("1/4"))
    assert ran.returncode == 1
    assert not (shards.tmp / "summary" / "rust.tsv").exists()


@pytest.mark.parametrize("bad", ["0/4", "5/4", "1", "a/4", "1/0"])
def test_malformed_shard_is_red(shards: Shards, bad: str) -> None:
    """1 <= k <= n: a typo never quietly runs everything n times (#2199)."""
    shards.plant(package("alpha", str(shards.tree)))
    ran = shards.run_leg(MUTANTS_SHARD=bad)
    assert ran.returncode == 1
    want = [f"{TASK}: MUTANTS_SHARD='{bad}' is not a shard (k/n, 1 <= k <= n)"]
    assert ran.stderr.splitlines() == want
    assert ran.log == []


# What a change touches, judged in the gate (#2977): the leg under its
# gate task, on a change committed to a clone, the diff git's own.
GATE = "test:rust-mutants"
GATED = f"{GATE}: rust"
SOURCE = "pub fn answer() -> u32 {\n    42\n}\n"
CHANGED = "pub fn answer() -> u32 {\n    43\n}\n"


class Gated(Shards):
    """A clone whose branch holds one change to an adopting repository."""

    def change(self, path: str, text: str, *, doc_tests: bool = False) -> str:
        """Commit the base, origin/main's tip, then a change of one file.

        The planted tool names the survivor's mutant in the change, and
        misses it.

        Returns:
            The base.

        """
        self.plant(
            package("alpha", str(self.tree), doc_tests=doc_tests),
            listed=[SURVIVOR],
            shard=[SURVIVOR],
            result=outcomes(1, 0, 1),
            missed=[SURVIVOR],
        )
        self.track("src/lib.rs", SOURCE)
        self.files["touched"].write_text(f"{SURVIVOR}\n{NAMES[2]}\n")
        base = self.commit()
        self.git("update-ref", "refs/remotes/origin/main", base)
        self.track(path, text)
        self.commit()
        return base


@pytest.fixture
def _gate_task(as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the row as the gate's task does, with no event named."""
    as_task(GATE)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)


@pytest.fixture
def gated(
    _gate_task: None,
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Gated:
    """Give each row its own Gated, under the gate's task and no event.

    Returns:
        The row's Gated.

    """
    return Gated(tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd, store=store)


def test_the_gate_hands_cargo_mutants_the_change(gated: Gated) -> None:
    """The run, and every listing it counts by, take the real git diff.

    The listing the records are held to is the whole population's, and
    the excluded count is of what the change touches. The run's timeout
    is the leg's own, never one scaled to the runner.
    """
    base = gated.change("src/lib.rs", CHANGED)
    ran = gated.run_leg("gate", PLANT_STATUS="2")
    assert ran.returncode == 1
    assert ran.stdout.splitlines() == [
        f"{GATED}: judging what changed since {base}",
        f"{GATED}: mutating workspace (1 mutants, 1 excluded)",
        compiling(GATED),
        f"{GATED}: survived: {SURVIVOR}",
        counted(GATED, 1, 0, survived=1, excluded=1),
        limits(GATED),
    ]
    assert ran.stderr.splitlines() == [RED[0].replace(LABEL, GATED), RED[1]]
    assert mutating(ran.log) == [
        "cargo mutants --list --no-config --package alpha --all-features",
        f"cargo mutants --list --no-config --in-diff DIFF {ALPHA}",
        "cargo mutants --list --in-diff DIFF --package alpha --all-features",
        f"{RUN} --timeout 300 {NEXTEST} --in-diff DIFF --package alpha --all-features",
    ]
    diff = gated.files["diff"].read_text().splitlines()
    assert diff[2:] == [
        "--- a/src/lib.rs",
        "+++ b/src/lib.rs",
        "@@ -1,3 +1,3 @@",
        " pub fn answer() -> u32 {",
        "-    42",
        "+    43",
        " }",
    ]
    assert not (gated.tree / "change.diff").exists()


def test_the_doc_tests_run_as_the_first_run_did(gated: Gated) -> None:
    """In place, under the gate's timeout, and with no shard of the few left.

    It is cut to the change as the first was (#3907): a name filter alone
    leaves in every deletion of a struct field.
    """
    gated.change("src/lib.rs", CHANGED, doc_tests=True)
    ran = gated.run_leg("gate", CI="true", **gated.shard_env("1/2"))
    assert ran.stdout.splitlines()[2] == doc_testing(1, GATED).replace(
        "workspace", "workspace, shard 1/2"
    )
    assert mutating(ran.log)[-1] == (
        f"{RUN} --in-place --timeout 300 {DOC_TESTS} --in-diff DIFF"
        r" --re ^src/lib\.rs:12:5: replace answer \-> u32 with 0$"
        " --package alpha --all-features"
    )
    assert gated.files["building"].read_text().splitlines() == [BUILDING, BUILDING]


def test_doc_tests_that_leave_the_tree_changed_are_red_for_it(gated: Gated) -> None:
    """The tree is held after the second run as after the first (#3158).

    What the two judged is said, and nothing is built for the survivor (#3374).
    """
    gated.change("src/lib.rs", CHANGED, doc_tests=True)
    ran = gated.run_leg("gate", CI="true", PLANT_DOC_LEFT="Cargo.toml")
    assert ran.returncode == 1
    assert ran.stderr.splitlines()[0] == (
        f"{GATED}: left changed after the run:  M Cargo.toml"
    )
    assert f"{GATED}: survived: {SURVIVOR}" in ran.stdout.splitlines()
    assert compiling(GATED) not in ran.stdout.splitlines()


def test_the_gate_asks_of_a_survivor_only_whether_its_file_was_built(
    gated: Gated,
) -> None:
    """One the build read is `survived`, its line unmeasured, and red (#3907).

    The report would count it at zero. The other was not built, and is not red.
    """
    gated.change("src/lib.rs", CHANGED)
    gated.files["missed"].write_text(f"{SURVIVOR}\n{SERVICE}\n")
    gated.files["outcomes.json"].write_text(json.dumps(outcomes(2, 0, 2)))
    gated.files["lcov"].write_text(lcov("src/lib.rs", l12=0))
    ran = gated.run_leg("gate", PLANT_STATUS="2")
    assert ran.returncode == 1
    assert ran.stdout.splitlines()[2:-1] == [
        compiling(GATED, 2),
        f"{GATED}: survived: {SURVIVOR}",
        f"{GATED}: not built here: {SERVICE}",
        counted(GATED, 2, 0, survived=1, not_built=1, excluded=1),
    ]
    # The check is the last thing started: no test runs under coverage.
    assert ran.log[-1] == CHECK
    assert covering(ran.log) == []


def test_a_gate_survivor_the_build_did_not_read_is_green(gated: Gated) -> None:
    """No survivor is left, so the leg is not red (#3360)."""
    gated.change("src/lib.rs", CHANGED)
    gated.files["missed"].write_text(f"{SERVICE}\n")
    ran = gated.run_leg("gate", PLANT_STATUS="2")
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines()[2:-1] == [
        compiling(GATED),
        f"{GATED}: not built here: {SERVICE}",
        counted(GATED, 1, 0, not_built=1, excluded=1),
    ]


def test_a_gate_shard_takes_its_share_of_the_change(gated: Gated) -> None:
    """The matrix's shard cuts the listing and the run of the change alike."""
    gated.change("src/lib.rs", CHANGED)
    ran = gated.run_leg("gate", PLANT_STATUS="2", MUTANTS_SHARD="2/4")
    share = f"--shard 1/4 --sharding round-robin --in-diff DIFF {ALPHA}"
    assert mutating(ran.log)[-2:] == [
        f"cargo mutants --list {share}",
        f"{RUN} --timeout 300 {NEXTEST} {share}",
    ]


def test_the_gate_on_a_runner_mutates_the_checkout_itself(gated: Gated) -> None:
    """In place in the gate's use too, beside its own flags (#3158)."""
    gated.change("src/lib.rs", CHANGED)
    ran = gated.run_leg("gate", PLANT_STATUS="2", CI="true")
    assert mutating(ran.log)[-1] == (
        f"{RUN} --in-place --timeout 300 {NEXTEST} --in-diff DIFF {ALPHA}"
    )


def test_a_change_touching_no_mutant_runs_nothing(gated: Gated) -> None:
    """The tool lists nothing in the diff: green, and nothing is built."""
    gated.change("README.md", "words\n")
    gated.files["listed"].write_text("")
    gated.files["touched"].write_text("")
    ran = gated.run_leg("gate")
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines()[1:] == [
        f"{GATED}: mutating workspace (0 mutants, 0 excluded)",
        f"{GATED}: workspace: no mutants in this shard, nothing to run",
        counted(GATED, 0, 0),
        limits(GATED),
    ]
    assert not [c for c in ran.log if c.startswith("cargo mutants --output")]


@pytest.mark.parametrize(
    ("path", "text"),
    [
        (CONFIG, "# touched\n"),
        ("mise.lock", '[[tools."cargo:cargo-mutants"]]\nversion = "27.2.0"\n'),
    ],
    ids=["adoption", "tool"],
)
def test_a_change_to_the_leg_itself_is_judged_by_its_lines(
    gated: Gated, path: str, text: str
) -> None:
    """The tool is handed that file's diff and nothing more (#3059)."""
    base = gated.change(path, text)
    gated.files["listed"].write_text("")
    gated.files["touched"].write_text("")
    ran = gated.run_leg("gate")
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines()[0] == f"{GATED}: judging what changed since {base}"
    assert calls(ran.log) == [
        METADATA,
        "cargo mutants --list --no-config --package alpha --all-features",
        f"cargo mutants --list --no-config --in-diff DIFF {ALPHA}",
        "cargo mutants --list --in-diff DIFF --package alpha --all-features",
    ]
    diff = gated.files["diff"].read_text().splitlines()
    assert [line for line in diff if line.startswith("diff ")] == [
        f"diff --git a/{path} b/{path}"
    ]


def test_a_change_with_no_mutant_starts_no_shard(gated: Gated) -> None:
    """A count of 0 and no shard, from listings alone (#3175)."""
    base = gated.change("src/lib.rs", CHANGED)
    gated.files["listed"].write_text("")
    ran = gated.run_leg("listing", "4")
    assert (ran.returncode, ran.stderr) == (0, "")
    assert ran.stdout.splitlines() == [
        f"{GATED}: judging what changed since {base}",
        f"{GATED}: 0 mutants listed",
    ]
    assert gated.files["output"].read_text() == "count=0\nshards=[]\nof=0\n"
    assert calls(ran.log) == [
        METADATA,
        "cargo mutants --list --no-config --package alpha",
        "cargo mutants --list --in-diff DIFF --package alpha --all-features",
    ]


def many(count: int) -> str:
    """Plant a listing of this many mutants.

    Returns:
        Its text, a line each.

    """
    return "".join(f"src/lib.rs:{n}:5: replace == with !=\n" for n in range(count))


def test_the_shards_are_the_largest_runs(gated: Gated) -> None:
    """Runs of 45 and 30 mutants under a count of 4: shards 1 and 2 of 2."""
    gated.change("src/lib.rs", CHANGED)
    root = str(gated.tree)
    gated.plant(package("alpha", root), package("ext", root, default=["pg18"]))
    gated.files["listed"].write_text(many(45))
    gated.files["extension"].write_text(many(30))
    ran = gated.run_leg("listing", "4")
    assert (ran.returncode, ran.stderr) == (0, "")
    assert ran.stdout.splitlines()[-1] == f"{GATED}: 75 mutants listed"
    assert gated.files["output"].read_text() == "count=75\nshards=[1, 2]\nof=2\n"
    assert mutating(ran.log) == [
        "cargo mutants --list --no-config --package alpha --package ext",
        "cargo mutants --list --in-diff DIFF --package alpha --all-features",
        "cargo mutants --list --in-diff DIFF --package ext --features pg_test",
    ]
    # Nothing is compiled, so no Postgres is provisioned.
    assert "provision" not in ran.log


def test_an_extension_alone_is_listed(gated: Gated) -> None:
    """A workspace with no plain member lists no empty run."""
    gated.change("src/lib.rs", CHANGED)
    gated.plant(package("ext", str(gated.tree), default=["pg18"]))
    gated.files["extension"].write_text(f"{NAMES[2]}\n")
    ran = gated.run_leg("listing", "4")
    assert (ran.returncode, ran.stderr) == (0, "")
    assert gated.files["output"].read_text() == "count=1\nshards=[1]\nof=1\n"
    assert len(mutating(ran.log)) == 2


def test_a_record_leaves_the_count_and_a_stale_one_is_red(gated: Gated) -> None:
    """A change with no mutant still has its records held (#1987, #3175)."""
    gated.change("src/lib.rs", source(l19=f"    {MARK} {EQUAL}: one value"))
    gated.files["listed"].write_text(f"{NAMES[2]}\n")
    ran = gated.run_leg("listing", "4")
    assert (ran.returncode, ran.stderr) == (0, "")
    assert ran.stdout.splitlines()[-1] == f"{GATED}: 0 mutants listed"
    gated.files["output"].unlink()
    gated.track("src/lib.rs", source(l3=f"    {MARK} delete !: the flag is set"))
    ran = gated.run_leg("listing", "4")
    assert ran.returncode == 1
    assert ran.stderr.splitlines() == [
        (
            f"{GATED}: src/lib.rs:3: {MARK} delete ! is stale:"
            " no such mutant at line 4 — delete it"
        )
    ]
    assert not gated.files["output"].exists()


def test_every_record_that_explains_nothing_is_one_refusal_each(
    gated: Gated,
) -> None:
    """The listing raises them in one group, the leg their subject."""
    stale = f"    {MARK} delete !: the flag is set"
    gated.change("src/lib.rs", source(l3=stale, l7=stale))
    gated.enter()
    with pytest.RaisesGroup(
        *(
            pytest.RaisesExc(
                findings.RefusedError,
                match=rf"^src/lib\.rs:{line}: .* is stale: ",
                check=lambda refused: refused.subject == "rust",
            )
            for line in (3, 7)
        ),
        match=r"^a record explains nothing$",
    ):
        helper.main(["listing", "4"])


def test_the_listing_holds_the_explanations_before_it_lists(gated: Gated) -> None:
    """A malformed record is red by name, and nothing is listed."""
    gated.change("src/lib.rs", source(l19=f"    {MARK} {EQUAL}:"))
    ran = gated.run_leg("listing", "4")
    assert ran.returncode == 1
    assert ran.stderr.splitlines()[0] == (
        f"{GATED}: src/lib.rs:19: {MARK} {EQUAL} gives no reason"
    )
    assert ran.log == []


def test_the_listing_names_a_missing_tool(gated: Gated) -> None:
    """No cargo-mutants: its install, as the leg names it."""
    gated.change("src/lib.rs", CHANGED)
    ran = gated.run_leg("listing", "4", PATH=isolated(gated, "cargo"))
    assert ran.returncode == 1
    assert ran.stderr.splitlines()[0].startswith(f"{GATED}: cargo-mutants missing")


def test_the_listing_skips_clean_where_rust_is_not_adopted(gated: Gated) -> None:
    """No .cargo/mutants.toml: the task's own skip, and no output."""
    gated.track("Cargo.toml", "[workspace]\n")
    ran = gated.run_leg("listing", "4")
    assert (ran.returncode, ran.stderr) == (0, "")
    assert ran.stdout == f"{GATED}: no {CONFIG} tracked, skipped\n"
    assert not gated.files["output"].exists()


@pytest.mark.parametrize(
    ("path", "want"),
    [("src/lib.rs", 4), ("README.md", 0), (CONFIG, 0)],
    ids=["rust", "another-file", "adoption"],
)
def test_the_runners_a_change_needs(gated: Gated, path: str, want: int) -> None:
    """The count where a Rust file changed, else none (#3059)."""
    base = gated.change(path, "// touched\n")
    gated.monkeypatch.chdir(gated.tree)
    assert helper.runners(base, 4) == want


def test_a_deleted_rust_file_needs_the_runners(gated: Gated) -> None:
    """A path the change removes is one it touches."""
    base = gated.change("src/lib.rs", CHANGED)
    gated.git("rm", "-q", "src/lib.rs")
    gated.commit()
    gated.monkeypatch.chdir(gated.tree)
    assert helper.runners(base, 4) == 4


def test_a_tree_without_rust_mutation_needs_no_runner(gated: Gated) -> None:
    """Not adopted: none, whatever the change touches."""
    base = gated.change("src/lib.rs", CHANGED)
    gated.git("rm", "-q", CONFIG)
    gated.monkeypatch.chdir(gated.tree)
    assert helper.runners(base, 4) == 0


def test_a_gate_with_no_base_judges_nothing(gated: Gated) -> None:
    """No origin/main to measure from: refused before anything is listed."""
    gated.change("src/lib.rs", CHANGED)
    gated.git("update-ref", "-d", "refs/remotes/origin/main")
    ran = gated.run_leg("gate")
    assert ran.returncode == 1
    assert ran.stderr.splitlines()[0] == (
        f"{GATE}: HEAD has no merge base with origin/main, so the change has no"
        " base to be measured from"
    )
    assert calls(ran.log) == [METADATA]


def test_the_gate_skips_clean_where_rust_is_not_adopted(gated: Gated) -> None:
    """No .cargo/mutants.toml: the task's own skip, nothing called."""
    gated.track("Cargo.toml", "[workspace]\n")
    ran = gated.run_leg("gate")
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == f"{GATED}: no {CONFIG} tracked, skipped\n"
    assert ran.log == []


# The build the runs start from (#3370).
MAKE = "cargo nextest run --no-run"


def making(name: str, command: str) -> str:
    """Spell the line that names one build before it starts.

    Returns:
        The line, under the leg's label.

    """
    return f"{LABEL}: building {name}: {command}"


def of_two_and_an_extension(planted: Planted) -> None:
    """Plant two plain members, and an extension at another major."""
    root = str(planted.tree)
    planted.plant(
        package("alpha", root),
        package("beta", root),
        package("ext", root, default=["pg18"]),
        result=outcomes(3, 3, 0),
    )
    planted.default = "17"


def test_the_build_is_each_member_alone_then_all_then_each_extension(
    planted: Planted,
) -> None:
    """In that order, each as the leg would have it built, whatever CI says."""
    of_two_and_an_extension(planted)
    ran = planted.run_leg("build", CI="true", **CALLERS)
    assert (ran.returncode, ran.stderr) == (0, "")
    alone = [f"{MAKE} --package {name} --all-features" for name in ("alpha", "beta")]
    whole = f"{MAKE} --package alpha --package beta --all-features"
    extension = "cargo test --no-run --package ext --features pg_test"
    assert ran.log == [
        METADATA,
        "provision",
        "major 17",
        *(f"{command} [-Iicu-pg17]" for command in (*alone, whole)),
        "major 18",
        f"{extension} [-Iicu-pg18]",
    ]
    assert planted.files["building"].read_text().splitlines() == [
        *[f"{BUILDING} [-Iicu-pg17]"] * 3,
        f"{BUILDING} [-Iicu-pg18]",
    ]
    assert ran.stdout.splitlines() == [
        *(making("workspace", command) for command in (*alone, whole)),
        f"{LABEL}: ext is a pgrx extension, mutated under its default major, pg18",
        making("ext-pg18", extension),
    ]


def test_the_build_is_handed_what_the_leg_hands_cargo_mutants(
    planted: Planted,
) -> None:
    """The last build of each run has its run's packages, features and environment."""
    of_two_and_an_extension(planted)
    started: list[tuple[list[str], dict[str, str]]] = []
    echoed = session.echoed

    def noted(argv: list[str], env: dict[str, str]) -> int:
        started.append((argv, env))
        return echoed(argv, env)

    planted.monkeypatch.setattr(session, "echoed", noted)
    assert planted.run_leg("build").returncode == 0
    assert planted.run_leg().returncode == 0
    made, ran = started[:4], started[4:]
    for (command, env), (run, given) in zip(made[2:], ran, strict=True):
        flags = command[command.index("--no-run") + 1 :]
        assert run[-len(flags) :] == flags
        assert env == given
        assert env.items() >= NO_REPOSITORY.items()
    assert [env for _, env in made[:2]] == [made[2][1]] * 2


def test_one_member_is_built_once(planted: Planted) -> None:
    """Alone is all together."""
    planted.plant(package("alpha", str(planted.tree)))
    ran = planted.run_leg("build")
    assert (ran.returncode, ran.stderr) == (0, "")
    assert ran.log == [METADATA, f"{MAKE} {ALPHA}"]


def test_a_build_that_fails_is_named_and_starts_nothing_after_it(
    planted: Planted,
) -> None:
    """The second member's: neither the whole nor the extension follows."""
    of_two_and_an_extension(planted)
    ran = planted.run_leg("build", PLANT_BROKEN="beta")
    broken = f"{MAKE} --package beta --all-features"
    assert (ran.returncode, ran.stderr) == (1, f"{LABEL}: {broken} exited 101\n")
    assert ran.log[-1] == f"{broken} [-Iicu-pg17]"


def test_a_crate_the_leg_could_not_run_is_a_build_refused(planted: Planted) -> None:
    """No headers for the plain members' major: named, and nothing is built."""
    of_two_and_an_extension(planted)
    planted.unpinned = {"17"}
    ran = planted.run_leg("build")
    assert ran.returncode == 1
    assert ran.stderr.splitlines() == [
        f"{TASK}: {PLANTED}",
        f"{LABEL}: workspace at pg17: no ICU headers for it are pinned (above)",
    ]
    assert ran.log == [METADATA, "provision"]


def test_a_build_skips_clean_where_rust_is_not_adopted(planted: Planted) -> None:
    """No .cargo/mutants.toml: the leg's own skip, and nothing called."""
    planted.track("Cargo.toml", "[workspace]\n")
    ran = planted.run_leg("build")
    assert (ran.returncode, ran.stderr, ran.log) == (0, "", [])
    assert ran.stdout == f"{LABEL}: no {CONFIG} tracked, skipped\n"


def test_a_build_needs_no_cargo_mutants(planted: Planted) -> None:
    """The job installs none, since the build is cargo's alone."""
    planted.plant(package("alpha", str(planted.tree)))
    (planted.bins / "cargo-mutants").unlink()
    ran = planted.run_leg("build", PATH=f"{planted.bins}:/usr/bin:/bin")
    assert (ran.returncode, ran.stderr) == (0, "")


def test_a_build_with_no_cargo_is_red_by_name(planted: Planted) -> None:
    """Adopted with no cargo pinned: refused, as the leg refuses it."""
    planted.plant(package("alpha", str(planted.tree)))
    ran = planted.run_leg("build", PATH=isolated(planted, "cargo-mutants"))
    assert (ran.returncode, ran.log) == (1, [])
    assert ran.stderr == standins.refused("audit:mutants", "cargo")


# Each record, and the verdict over runs, through mutants_rust.py's own
# functions.
def at_line(path: str, number: int, content: str) -> list[helper.Record]:
    """Read the records of a file holding `content` at line `number`.

    Returns:
        Its records.

    """
    return helper.records_in(path, "\n" * (number - 1) + content + "\n")


def test_a_trailing_record_derives_its_lines_pattern() -> None:
    """Code before the comment: the site is the comment's own line."""
    (record,) = at_line("src/lib.rs", 20, f"if a == b {{ {MARK} {EQUAL}: one value")
    assert record.pattern == DERIVED


def test_a_record_on_the_line_above_derives_the_next_lines_pattern() -> None:
    """A comment alone on its line: the site is the line below it."""
    (record,) = at_line("src/lib.rs", 19, f"    {MARK} {EQUAL}: one value")
    assert record.pattern == DERIVED


def test_a_record_in_a_file_the_run_does_not_mutate_is_red() -> None:
    """No mutant of the listing is in its file: named, never matched."""
    found = at_line("src/other.rs", 2, f"    {MARK} delete !: why")
    want = [f"src/other.rs:2: {MARK} delete ! is in no mutated file"]
    assert helper.unmatched(found, NAMES) == want


def test_a_stale_record_is_red_by_file_and_line() -> None:
    """Its file is mutated, but no mutant of its text is at its site."""
    found = [
        *at_line("src/lib.rs", 3, f"    {MARK} delete !: why"),
        *at_line("src/lib.rs", 19, f"    {MARK} {EQUAL}: why"),
    ]
    want = [
        (
            f"src/lib.rs:3: {MARK} delete ! is stale:"
            " no such mutant at line 4 — delete it"
        )
    ]
    assert helper.unmatched(found, NAMES) == want


def test_a_name_off_the_listing_form_holds_no_record() -> None:
    """A listing line that is no `path:line:col:` name adds no file."""
    found = at_line("src/lib.rs", 19, f"    {MARK} {EQUAL}: why")
    want = [f"src/lib.rs:19: {MARK} {EQUAL} is in no mutated file"]
    assert helper.unmatched(found, ["a listing banner"]) == want


def test_a_line_no_file_has_is_no_site() -> None:
    """More digits than Python reads: the survivor stands (#3660)."""
    named = f"src/lib.rs:{'1' * 5000}:1: delete !"
    assert [line for _, _, line in helper.sites([named, SURVIVOR])] == [12]


def test_a_name_no_path_can_hold_is_refused(tmp_path: Path) -> None:
    """A NUL in a survivor's file, or in one the build read (#3685)."""
    with pytest.raises(decoded.UndecodableError, match=r"^a survivor's file is not a "):
        helper.sites(["src/\0.rs:1:1: delete !"])
    (tmp_path / "a.d").write_text("src/\0.rs:\n")
    with pytest.raises(
        decoded.UndecodableError, match=r"^a file the build read is not"
    ):
        helper.sources_read(tmp_path)


def test_a_line_naming_no_mark_holds_no_record() -> None:
    """A file with no mark has no record, whatever else it says."""
    assert helper.records_in("src/lib.rs", "// mutants: other\nfn f() {}\n") == []


def test_a_source_gone_from_the_tree_holds_no_record() -> None:
    """Deleted and not staged: passed over, and the next is read (#3704)."""
    with trees.standing({"a.rs": None, "b.rs": f"{MARK} {EQUAL}: one value\n"}):
        assert [record.path for record in helper.read_records()] == ["b.rs"]


def run_of(
    tmp_path: Path,
    files: dict[str, str],
    *,
    status: int = 0,
    plan: tuple[int, int, int] = (3, 3, 3),
) -> helper.Run:
    """Plant one run's output directory, as cargo-mutants leaves it.

    It is a pgrx extension's, so no survivor starts a measurement.

    Returns:
        The run, `a`, its listing NAMES.

    """
    out = tmp_path / "a"
    for relative, text in ({"timeout.txt": ""} | files).items():
        path = out / "mutants.out" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    target = helper.Target("a", [], {}, pgrx=True)
    return helper.Run(
        target,
        helper.Plan(*plan),
        list(NAMES),
        out / "limits",
        helper.Pass(out, status),
    )


@pytest.fixture
def summarised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point MUTANTS_SUMMARY_DIR at a row's own directory.

    Returns:
        Where the leg writes rust.tsv.

    """
    folder = tmp_path / "summary"
    monkeypatch.setenv("MUTANTS_SUMMARY_DIR", str(folder))
    return folder / "rust.tsv"


@pytest.mark.parametrize(
    ("left", "said"),
    [
        (
            ({}, 4),
            "a: cargo mutants exited 4 — nothing judged (a red baseline is exit 4)",
        ),
        (({}, 0), "a: cargo mutants wrote no outcomes.json"),
        (({"outcomes.json": "{"}, 0), "a: outcomes.json: "),
        (
            ({"outcomes.json": '{"total_mutants": 1}'}, 0),
            "a: outcomes.json states no caught",
        ),
    ],
    ids=["a red baseline", "no outcomes", "undecodable outcomes", "a count unstated"],
)
def test_a_run_that_judged_nothing_is_red_and_unsummarised(
    left: tuple[dict[str, str], int],
    said: str,
    tmp_path: Path,
    summarised: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each run that judged nothing is a finding; no summary is written."""
    files, status = left
    verdict = helper.judge([run_of(tmp_path, files, status=status)], [])
    assert launcher.ended(lambda: helper.report(verdict, (1, 1))) == 1
    err = capfd.readouterr().err
    assert err.startswith(f"{LABEL}: {said}")
    assert err.splitlines()[-len(RED) :] == RED
    assert not summarised.exists()


def test_a_run_that_judged_nothing_says_what_a_limit_ended(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The cap ended two programs of the unmutated run: said beside its red."""
    run = run_of(tmp_path, {}, status=4)
    run.limits.mkdir()
    (run.limits / "ended").write_text("a\n")
    (run.limits / "capped").write_text("a\nb\n")
    verdict = helper.judge([run], [])
    assert launcher.ended(lambda: helper.report(verdict, (1, 1))) == 1
    out = capfd.readouterr().out
    assert out.splitlines()[-1] == limits(LABEL, cpu=1, capped=2)


def test_a_red_leg_is_one_group_ending_on_the_verdict(tmp_path: Path) -> None:
    """The run that judged nothing, then the leg's own refusal."""
    verdict = helper.judge([run_of(tmp_path, {})], [])
    with pytest.RaisesGroup(
        pytest.RaisesExc(findings.RefusedError, match=r" wrote no outcomes\.json$"),
        pytest.RaisesExc(findings.RefusedError, match=r"^red — delete code "),
        match=f"^{LABEL}$",
    ):
        helper.report(verdict, (1, 1))


def test_a_clean_run_is_green_and_summarised(
    tmp_path: Path, summarised: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every mutant caught or timed out: green, the counts written."""
    files = {"outcomes.json": json.dumps(outcomes(3, 1, 0, 1)), "missed.txt": ""}
    run = run_of(tmp_path, files, plan=(3, 2, 2))
    status = launcher.ended(lambda: helper.report(helper.judge([run], []), (1, 1)))
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out.splitlines() == [
        counted(LABEL, 3, 2, excluded=1),
        limits(LABEL),
    ]
    assert summarised.read_text() == "1/1\t3\t2\t0\t1\twhole\n"


def test_no_run_is_nothing_judged_and_green(
    summarised: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """No run: zero of everything, still summarised under its shard."""
    assert launcher.ended(lambda: helper.report(helper.judge([], []), (1, 2))) == 0
    assert capfd.readouterr().out.splitlines() == [
        counted(f"{LABEL}: shard 1/2", 0, 0),
        limits(LABEL),
    ]
    assert summarised.read_text() == "1/2\t0\t0\t0\t0\twhole\n"


def test_no_summary_dir_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unset, the leg is a local run: nothing for a totals job."""
    monkeypatch.delenv("MUTANTS_SUMMARY_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    helper.summary("1/1\tskipped")
    assert list(tmp_path.iterdir()) == []


def test_an_empty_shard_counts_its_exclusions_and_judges_nothing(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A shard with nothing to run: its exclusions counted, nothing judged."""
    run = helper.Listed(helper.Plan(4, 1, 0), list(NAMES))
    assert launcher.ended(lambda: helper.report(helper.judge([run], []), (1, 1))) == 0
    assert capfd.readouterr().out.splitlines() == [
        counted(LABEL, 0, 0, excluded=3),
        limits(LABEL),
    ]


def test_a_run_the_leg_found_red_is_named_in_order(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A logged message is a finding as written, in the order of the runs."""
    run = run_of(tmp_path, {}, status=4)
    verdict = helper.judge(["pkg: no Postgres could be provisioned", run], [])
    assert launcher.ended(lambda: helper.report(verdict, (1, 1))) == 1
    assert capfd.readouterr().err.splitlines()[:2] == [
        f"{LABEL}: pkg: no Postgres could be provisioned",
        (
            f"{LABEL}: a: cargo mutants exited 4"
            " — nothing judged (a red baseline is exit 4)"
        ),
    ]


def test_a_record_matching_nothing_is_red_after_the_runs(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A record in no mutated file: named, red."""
    files = {"outcomes.json": json.dumps(outcomes(3, 3, 0)), "missed.txt": ""}
    found = at_line("src/other.rs", 2, f"    {MARK} delete !: why")
    verdict = helper.judge([run_of(tmp_path, files)], found)
    assert launcher.ended(lambda: helper.report(verdict, (1, 1))) == 1
    assert capfd.readouterr().err.splitlines()[0] == (
        f"{LABEL}: src/other.rs:2: {MARK} delete ! is in no mutated file"
    )


# mutants_rust.py's reader of `.cargo/mutants.toml`, on planted text (#1486).
def test_every_entry_under_its_reason_is_clean() -> None:
    """A `#` line above each entry, blank lines between allowed."""
    text = (
        "exclude_re = [\n"
        "  # the width is a constant\n"
        '  "replace width",\n'
        "  # a log line\n"
        "\n"
        '  "delete log",\n'
        "]\n"
    )
    assert helper.unexplained(text) == []


def test_an_entry_with_no_reason_is_named_with_its_line() -> None:
    """The second entry follows the first, not a comment."""
    text = 'exclude_re = [\n  # why\n  "one",\n  "two",\n]\n'
    want = [(4, "exclude_re", '"two"')]
    assert helper.unexplained(text) == want


def test_an_entry_on_the_opening_line_has_nowhere_for_a_reason() -> None:
    """`key = ["x"]` is named as such, for either key."""
    text = 'exclude_globs = ["src/gen.rs"]\n'
    want = [(1, "exclude_globs", "an entry on the opening line")]
    assert helper.unexplained(text) == want


def test_a_closing_bracket_on_the_entry_ends_the_list() -> None:
    """After `"x"]`, a quoted line is not an entry."""
    text = 'exclude_re = [\n  # why\n  "x"]\n"not = an entry"\n'
    assert helper.unexplained(text) == []


def test_other_keys_are_not_read() -> None:
    """Only the two exclusion lists carry the rule."""
    text = 'additional_cargo_args = [\n  "--all-features",\n]\n'
    assert helper.unexplained(text) == []


# mutants_rust.py's other readers, directly (#1486).
def test_a_listing_names_each_line_with_anything_on_it() -> None:
    """Blank and whitespace-only lines are not mutants."""
    assert helper.mutant_names("a\n\n  \t\nb\n") == ["a", "b"]
    assert helper.mutant_names("") == []


def test_excluded_is_the_unconfigured_minus_the_configured() -> None:
    """Never the shard's figure."""
    # The seven of every configuration minus the five listed.
    assert helper.Plan(every=7, listed=5, here=1).excluded == 2


def test_a_timeout_is_killed() -> None:
    """Caught plus timeout is killed; missed is survived."""
    counts = {"total_mutants": 6, "caught": 3, "timeout": 2, "missed": 1}
    assert helper.tally(counts) == (6, 5, 1)


def test_a_count_not_stated_is_named_never_zero() -> None:
    """Absent, null, a string or a bool is not a stated count."""
    counts = {"total_mutants": 6, "caught": None, "timeout": "2", "missed": True}
    want = ["caught", "timeout", "missed"]
    assert helper.missing_counts(counts) == want
    every = list(helper.COUNTS)
    assert helper.missing_counts([]) == every
    complete = dict.fromkeys(helper.COUNTS, 0)
    assert helper.missing_counts(complete) == []


def test_red_is_a_survivor_or_a_run_that_judged_nothing() -> None:
    """Clean is neither."""
    assert not helper.red(helper.Verdict(total=3, killed=3))
    assert helper.red(helper.Verdict(survived=1))
    assert helper.red(helper.Verdict(runs=["x: exited 1"]))


def test_a_pattern_escapes_what_rusts_regex_escape_escapes() -> None:
    """Every meta character behind a backslash; `<`, `>`, `:` and `!` bare."""
    assert helper.escape(r"a.b+c*?()|[]{}^$#&-~\\") == (
        r"a\.b\+c\*\?\(\)\|\[\]\{\}\^\$\#\&\-\~\\\\"
    )
    assert helper.escape("-> Option<u8> with None!:") == (r"\-> Option<u8> with None!:")


def test_a_record_reads_its_mutation_up_to_the_first_colon_and_space() -> None:
    """`String::new()` is part of the mutation; `: ` begins the reason."""
    content = (
        "    v // mutants:equivalent replace f -> String"
        " with String::new(): the caller trims: always empty here"
    )
    (record,) = at_line("crates/a/src/x.rs", 7, content)
    # The site the planted hit's record names.
    assert record.site == 7
    assert record.mutation == "replace f -> String with String::new()"
    assert record.reason == "the caller trims: always empty here"
    assert record.pattern == (
        r"^crates/a/src/x\.rs:7:[0-9]+:"
        r" replace f \-> String with String::new\(\)( in .*)?$"
    )


def test_a_derived_pattern_matches_its_site_with_or_without_a_function() -> None:
    """Any column, an optional ` in <fn>`, and nothing else."""
    (record,) = at_line("src/lib.rs", 19, f"  {MARK} {EQUAL}: why")
    pattern = re.compile(record.pattern)
    for name in (
        "src/lib.rs:20:9: replace == with != in check",
        "src/lib.rs:20:13: replace == with !=",
    ):
        assert pattern.search(name) is not None, name
    for name in (
        "src/lib.rs:21:9: replace == with != in check",
        "src/lib.rs:200:9: replace == with != in check",
        "xsrc/lib.rs:20:9: replace == with != in check",
        "src/libXrs:20:9: replace == with != in check",
        "src/lib.rs:20:9: replace == with !== in check",
    ):
        assert pattern.search(name) is None, name


def test_a_malformed_record_is_named_for_its_first_fault() -> None:
    """No mutation outranks no reason; a colon or blanks are no reason."""
    rows = (
        (f"{MARK}", "names no mutation"),
        (f"{MARK} : why", "names no mutation"),
        (f"{MARK}   ", "names no mutation"),
        (f"{MARK} {EQUAL}", f"{EQUAL} gives no reason"),
        (f"{MARK} {EQUAL}:", f"{EQUAL} gives no reason"),
        (f"{MARK} {EQUAL}:  \t", f"{EQUAL} gives no reason"),
    )
    for comment, fault in rows:
        found = at_line("src/lib.rs", 19, f"  {comment}")
        want = [f"src/lib.rs:19: {MARK} {fault}"]
        assert helper.malformed(found) == want
    sound = at_line("src/lib.rs", 19, f" {MARK} {EQUAL}: why")
    assert helper.malformed(sound) == []


def test_a_pinned_entry_is_an_exclude_re_entry_holding_a_position() -> None:
    """Digits between colons, in exclude_re only."""
    text = (
        "exclude_re = [\n"
        "  # one\n"
        '  "a\\\\.rs:20:9: replace",\n'
        "  # two\n"
        '  "a\\\\.rs:[0-9]+:[0-9]+: replace",\n'
        "  # three\n"
        '  "a:1: b",\n'
        "]\n"
        "exclude_globs = [\n"
        "  # four\n"
        '  "x:1:2:",\n'
        "]\n"
    )
    want = [(3, '"a\\\\.rs:20:9: replace"')]
    assert helper.positions(text) == want


def test_only_0_2_and_3_are_judged() -> None:
    """4 is a red baseline; 1 is a failure to run."""
    want = frozenset({0, 2, 3})
    assert want == helper.JUDGED


def test_each_pgrx_step_is_handed_the_legs_environment(planted: Planted) -> None:
    """Provisioning, each ICU check and each compile read the leg's own."""
    root = str(planted.tree)
    planted.plant(
        package("alpha", root),
        package("ext", root, default=["pg18"]),
        result=outcomes(3, 3, 0),
    )
    planted.default = "18"
    ran = planted.run_leg()
    assert ran.returncode == 0, ran.stderr
    # provision; the workspace's check and compile; the extension's.
    assert planted.handed == [os.environ] * 5


def test_an_unset_shard_is_the_whole_population(planted: Planted) -> None:
    """No MUTANTS_SHARD: 1/1, named so in the totals' row."""
    planted.track("Cargo.toml", "[workspace]\n")
    ran = planted.run_leg(MUTANTS_SUMMARY_DIR=str(planted.tmp / "summary"))
    assert ran.returncode == 0, ran.stderr
    assert (planted.tmp / "summary" / "rust.tsv").read_text() == "1/1\tskipped\n"


def test_a_config_that_is_not_utf8_is_refused(planted: Planted) -> None:
    """cargo-mutants reads no such config either, so nothing is started."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(2, 2, 0))
    (planted.tree / CONFIG).write_bytes(b"# a \xff byte\n")
    planted.git("add", CONFIG)
    ran = planted.run_leg()
    assert (ran.returncode, ran.stdout) == (1, "")
    assert ran.stderr == (
        f"audit:mutants: {CONFIG}: not UTF-8: byte 4 cannot be decoded\n"
    )


def test_a_config_gone_from_the_tree_is_refused(planted: Planted) -> None:
    """Tracked, and deleted from the disk: named, never a traceback (#3660)."""
    planted.plant(package("alpha", str(planted.tree)), result=outcomes(2, 2, 0))
    (planted.tree / CONFIG).unlink()
    ran = planted.run_leg()
    assert (ran.returncode, ran.stdout) == (1, "")
    assert ran.stderr.startswith(f"audit:mutants: {CONFIG}: ")
    assert "No such file or directory" in ran.stderr


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """An argument that is no mode of the leg's: argparse's exit 2."""
    with pytest.raises(SystemExit) as ended:
        helper.main(["extra"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines()[-1] == (
        "belt mutants-rust: error: argument mode: invalid choice: 'extra'"
        " (choose from 'gate', 'listing', 'build')"
    )


def test_every_run_adds_to_the_verdict(tmp_path: Path) -> None:
    """Two runs: their counts, exclusions and survivors summed, in order."""
    first = run_of(
        tmp_path / "first",
        {"outcomes.json": json.dumps(outcomes(3, 2, 1)), "missed.txt": f"{SURVIVOR}\n"},
        plan=(3, 2, 2),
    )
    second = run_of(
        tmp_path / "second",
        {"outcomes.json": json.dumps(outcomes(2, 1, 1)), "missed.txt": f"{NAMES[0]}\n"},
        plan=(4, 2, 2),
    )
    verdict = helper.judge([first, second], [])
    assert (verdict.total, verdict.killed, verdict.survived, verdict.excluded) == (
        5,
        3,
        2,
        3,
    )
    assert verdict.survivors == [SURVIVOR, NAMES[0]]


def test_each_entry_is_read_with_its_line_key_and_reason() -> None:
    """A list ends at its bracket; a quoted line after it is no entry."""
    text = (
        "exclude_re = [\n"
        "  # why\n"
        '  "a",\n'
        '  "b",\n'
        "]\n"
        '"not = an entry"\n'
        'exclude_globs = ["c"]\n'
        "'not an entry either'\n"
        "exclude_globs = [\n"
        "  'e',\n"
        "]\n"
    )
    assert helper.entries(text) == [
        helper.Entry(3, "exclude_re", '"a"', explained=True),
        helper.Entry(4, "exclude_re", '"b"', explained=False),
        helper.Entry(
            7, "exclude_globs", "an entry on the opening line", explained=False
        ),
        helper.Entry(10, "exclude_globs", "'e'", explained=False),
    ]


def test_the_first_mark_on_a_line_is_the_record() -> None:
    """A reason may quote the mark: it is the reason's text."""
    content = f"if a == b {{ {MARK} {EQUAL}: says {MARK} x: y"
    (record,) = at_line("src/lib.rs", 20, content)
    assert (record.mutation, record.reason) == (EQUAL, f"says {MARK} x: y")


def test_what_ended_at_a_limit_is_one_line_after_its_names(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each mutant the tool timed out, then every count (#3173, #3211)."""
    ended = helper.Verdict(ended=3, capped=1, timed_out=["a.rs:1:1: x", "b.rs:2:2: y"])
    helper.at_limits(ended)
    assert capfd.readouterr().out.splitlines() == [
        f"{LABEL}: timed out: a.rs:1:1: x",
        f"{LABEL}: timed out: b.rs:2:2: y",
        (
            f"{LABEL}: ended at a limit: 3 test runs by the CPU limit,"
            " 1 by the memory cap, 2 mutants by the tool's own timeout"
        ),
    ]
