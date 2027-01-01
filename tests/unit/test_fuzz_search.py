"""Table tests for what the scheduled fuzz search keeps (#1897).

The commands under test are `fuzz-search-rust` (audit:fuzz) and
`fuzz-search-go` (audit:go-fuzz), called in process in a planted git
tree, with the library they share (belt/fuzz_search.py), the one
measurement (belt/fuzz_measure.py) and the corpus copy
(belt/fuzz_corpus.py). Only the tools are stubs (`cargo`, `cargo-fuzz`,
`rustup`, `rustc`, the toolchain's `llvm-cov`, `go`), each logging what
it was handed:

- the search (`cargo fuzz run … <finds> <base>`, `go test -fuzz`)
  writes the planted finds where the real engine does and prints the
  planted progress lines; a planted crash is written where libFuzzer
  and Go write one, and fails the run;
- libFuzzer's merge (`-merge=1`) adds each find whose name the corpus
  lacks;
- the measurement (`cargo fuzz coverage` then `llvm-cov`, `go test
  -coverprofile` then `go tool cover`) answers 10% plus one point per
  corpus file whose bytes start `raise`, so a row states which finds
  raise the figure.

Every stub also fails, or answers nothing, on a STUB_ variable a row
sets, so each branch of the commands has a row asserting its message.

The run's length is read from planted logs through the library's own
reader. The workflow the search runs in is tests/repo/test_fuzz_search.py's.

A command is ended as the launcher ends it, so a refusal is its one
finding; a reader called alone is caught as the search catches it, its
refusal written and the run going on (#2706). A tree with nothing to
fuzz is the command's skip, unless FUZZ_TARGET names a target there.

Each row asserts the message, not just the exit status: a planted row
scored on exit alone can pass for the wrong reason.
"""

import io
import itertools
import os
import re
import subprocess
import sys
import types
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    decoded,
    findings,
    fuzz_corpus,
    fuzz_measure,
    fuzz_search,
    fuzz_search_go,
    fuzz_search_rust,
    launcher,
    tracked,
)
from belt.no_repository import NO_REPOSITORY
from tests.support import shared as support
from tests.support import standins
from tests.support.answering import Answer, Call, answering

if TYPE_CHECKING:
    from collections.abc import Callable


HOST = "x86_64-unknown-linux-gnu"
NIGHTLY = "nightly-2026-11-01"

RUSTC = support.RUSTC_STUB.replace(
    "#!/bin/sh\n",
    '#!/bin/sh\nif [ "$1 $2" = "--print sysroot" ]; then'
    ' [ -z "${STUB_SYSROOT_FAIL:-}" ] || exit 1;'
    ' echo "${STUB_SYSROOT}"; exit 0; fi\n',
    1,
)

RUSTUP = f"""\
#!/usr/bin/env bash
echo "$*" >> "${{STUB_DIR}}/rustup.log"
case "$1 $2" in
  "toolchain list") [[ -n ${{STUB_NO_NIGHTLY:-}} ]] || echo "{NIGHTLY}-{HOST}" ;;
  *)
    [[ -n ${{STUB_NO_SRC:-}} ]] || echo rust-src
    echo "llvm-tools-{HOST}"
    ;;
esac
"""

# Present on PATH, never run: `cargo fuzz` goes through cargo.
CARGO_FUZZ = "#!/usr/bin/env bash\nexit 99\n"

# cargo: `fuzz list` the targets (STUB_TARGETS, else the one); `fuzz
# build` builds, or fails with STUB_BUILD_FAIL; `fuzz run` the search or
# the merge; `fuzz coverage` writes a profile naming
# the corpus it replayed. Each call is also logged with its toolchain,
# to cargo-toolchain.log, with its RUSTFLAGS, to cargo-rustflags.log,
# with git's variables, to cargo-git.log, and with its release profile,
# to cargo-profile.log. STUB_CRASH crashes
# the search of every target, or of STUB_CRASH_ONLY's alone;
# STUB_QUIET_CRASH prints no line saying what crashed. STUB_SLOW is the
# seconds one input of the target takes: at the search's `-timeout`, or
# at libFuzzer's own 1200 where it is given none, the search ends as
# libFuzzer ends it, in the lines a real one printed (#3909).
CARGO = """\
#!/usr/bin/env bash
echo "$*" >> "${STUB_DIR}/cargo.log"
echo "${RUSTUP_TOOLCHAIN:-unset} $*" >> "${STUB_DIR}/cargo-toolchain.log"
echo "$1 $2: ${RUSTFLAGS-unset}" >> "${STUB_DIR}/cargo-rustflags.log"
echo "$1 $2: ${GIT_DIR:-} ${GIT_INDEX_FILE:-}" >> "${STUB_DIR}/cargo-git.log"
{
  printf '%s' "$1 $2:"
  for name in "${!CARGO_PROFILE_RELEASE_@}"; do printf ' %s' "${name}=${!name}"; done
  printf '\\n'
} >> "${STUB_DIR}/cargo-profile.log"
case "$1 ${2:-}" in
  "metadata --no-deps")
    case "${STUB_METADATA:-}" in
      fail) exit 1 ;;
      none) echo '{}' ;;
      empty) echo '{"target_directory": ""}' ;;
      list) echo '[]' ;;
      *) printf '{"target_directory": "%s/target"}\\n' "${PWD}" ;;
    esac
    ;;
  "fuzz list")
    [[ -z ${STUB_LIST_FAIL:-} ]] || exit 1
    printf '%s\\n' ${STUB_TARGETS:-parse_marker}
    ;;
  "fuzz build") [[ -z ${STUB_BUILD_FAIL:-} ]] || exit 1 ;;
  "fuzz run")
    target=$6 first=$7 second=$8
    if [[ " $* " == *" -merge=1 "* ]]; then
      for ((i = 1; i <= ${STUB_MERGE_LINES:-0}; i++)); do echo "merge line ${i}"; done
      [[ -z ${STUB_MERGE_FAIL:-} ]] || exit 1
      for f in "${second}"/*; do
        [[ -f ${f} && ! -e ${first}/${f##*/} ]] || continue
        cp "${f}" "${first}/"
      done
      exit 0
    fi
    echo "base: $(cd "${second}" && ls -A | tr '\\n' ' ')" >> "${STUB_DIR}/cargo.log"
    [[ -z ${STUB_FINDS:-} ]] || cp "${STUB_FINDS}"/* "${first}/"
    echo "#2\tINITED cov: 10 ft: 10 corp: 1/1b"
    echo "#9\tNEW    cov: 12 ft: 12 corp: 2/2b"
    [[ -z ${STUB_SEARCH_FAIL:-} ]] || exit 1
    limit=1200
    for arg in "$@"; do
      case "${arg}" in -timeout=*) limit=${arg#*=} ;; *) ;; esac
    done
    if ((${STUB_SLOW:-0} >= limit)); then
      mkdir -p "fuzz/artifacts/${target}"
      printf S > "fuzz/artifacts/${target}/timeout-02aa629c"
      echo "ALARM: working on the last Unit for ${limit} seconds"
      echo "       and the timeout value is ${limit} (use -timeout=N to change)"
      echo "==1== ERROR: libFuzzer: timeout after ${limit} seconds"
      echo "SUMMARY: libFuzzer: timeout"
      exit 70
    fi
    if [[ -n ${STUB_CRASH:-} && ${STUB_CRASH_ONLY:-${target}} == "${target}" ]]; then
      mkdir -p "fuzz/artifacts/${target}"
      for name in ${STUB_CRASH}; do
        echo boom > "fuzz/artifacts/${target}/${name}"
      done
      if [[ -z ${STUB_QUIET_CRASH:-} ]]; then
        echo "thread '<unnamed>' panicked at src/lib.rs:7:3:"
        echo "range forms disagree"
        echo "==1== ERROR: libFuzzer: deadly signal"
        echo "SUMMARY: libFuzzer: deadly signal"
      fi
      echo "MS: 1 ChangeByte-; base unit: 0"
      exit 77
    fi
    ;;
  "fuzz coverage")
    target=$7 corpus=$8
    for ((i = 1; i <= ${STUB_MEASURE_LINES:-0}; i++)); do echo "replay line ${i}"; done
    [[ -z ${STUB_MEASURE_FAIL:-} ]] || exit 1
    mkdir -p "fuzz/coverage/${target}"
    echo "${corpus}" > "fuzz/coverage/${target}/coverage.profdata"
    ;;
  *) exit 1 ;;
esac
"""

# llvm-cov: STUB_LINES lines (100), 10 covered plus one per distinct
# line starting `raise` in the corpus; each call's arguments logged to
# llvm-cov.log. STUB_EXPORT is printed in place of that answer, and
# STUB_EXPORT_FAIL fails the call.
LLVM_COV = """\
#!/usr/bin/env bash
echo "$*" >> "${STUB_DIR}/llvm-cov.log"
if [[ -n ${STUB_EXPORT_FAIL:-} ]]; then
  echo "error: planted" >&2
  exit 1
fi
if [[ -n ${STUB_EXPORT:-} ]]; then
  echo "${STUB_EXPORT}"
  exit 0
fi
for arg in "$@"; do
  case "${arg}" in -instr-profile=*) profile=${arg#*=} ;; *) ;; esac
done
corpus=$(< "${profile}")
n=$(grep -h '^raise' "${corpus}"/* 2> /dev/null | sort -u | wc -l | tr -d ' ')
printf '{"data": [{"totals": {"lines": {"count": %s, "covered": %s}}}]}\\n' \\
  "${STUB_LINES:-100}" "$((10 + n))"
"""

# go: one package holding FuzzLoad (or STUB_GO_TARGETS, each listed as
# `-list` matches it), at STUB_GO_PKG in the module it is run in
# (default internal/policy; `.` its root), imported as STUB_GO_IMPORT.
# Each call is also logged with the directory it ran in, to go-dir.log,
# with its CGO_ENABLED, to go-env.log, with git's variables, to
# go-git.log, and with its GOCACHE, to go-cache.log. `test -fuzz`
# writes the planted finds into FuzzLoad's fuzz cache under GOCACHE and
# prints the planted log; with STUB_SEEN,
# the repository's path, it first copies the directory it runs in to
# seen-<target> and lists the repository's files in repository-<target>;
# with STUB_GO_CRASH (the names, space-separated) the plain pass (or
# STUB_GO_CRASH_PASS's, `-race`) of FuzzLoad writes each as a failing
# input among its seeds, prints Go's failure lines (none with
# STUB_GO_QUIET_CRASH) and fails. The measurement reads the seeds, and
# refuses a failing input among them, as the real replay would; it
# prints STUB_MEASURE_LINES lines first, and fails with
# STUB_MEASURE_FAIL. STUB_GO_FAIL names the one call (`$1 $2`) that
# fails, printing STUB_GO_FAIL_OUT and its error; STUB_DEPS=none lists
# no package, else each listed (the import, then STUB_DEPS_ALSO)
# follows a blank line, as Go prints a dependency outside the module;
# STUB_NO_TOTAL prints no total, and STUB_TOTAL is printed as one;
# STUB_GO_ELAPSED is how long a pass says it ran as it found its input;
# STUB_GO_DIR is the package's directory. STUB_BREAK_GIT names the call (`$1 $2`)
# that takes away the repository of the directory it runs in.
GO = """\
#!/usr/bin/env bash
echo "$*" >> "${STUB_DIR}/go.log"
echo "${PWD} $*" >> "${STUB_DIR}/go-dir.log"
echo "${CGO_ENABLED:-unset} $*" >> "${STUB_DIR}/go-env.log"
echo "${GOCACHE} $*" >> "${STUB_DIR}/go-cache.log"
echo "$1 $2: ${GIT_DIR:-} ${GIT_INDEX_FILE:-}" >> "${STUB_DIR}/go-git.log"
[[ "$1 ${2:-}" != "${STUB_BREAK_GIT:-}" ]] || mv .git .git.gone
if [[ "$1 ${2:-}" == "${STUB_GO_FAIL:-}" ]]; then
  [[ -z ${STUB_GO_FAIL_OUT:-} ]] || echo "${STUB_GO_FAIL_OUT}"
  echo "go: $1 $2 failed" >&2
  exit 1
fi
dir=${STUB_GO_PKG:-internal/policy}
import=${STUB_GO_IMPORT:-example.com/x/internal/policy}
seeds="${PWD}/${dir}/testdata/fuzz/FuzzLoad"
cache="${GOCACHE}/fuzz/${import}/FuzzLoad"
out=""
for arg in "$@"; do
  case "${arg}" in -coverprofile=* | -func=*) out=${arg#*=} ;; *) ;; esac
done
case "$1 ${2:-}" in
  "list ./...") echo "${import}" ;;
  "list -f")
    [[ $3 == "{{.Dir}}" ]] || exit 1
    if [[ -n ${STUB_GO_DIR:-} ]]; then echo "${STUB_GO_DIR}"
    elif [[ ${dir} == . ]]; then echo "${PWD}"; else echo "${PWD}/${dir}"; fi
    ;;
  "list -deps")
    [[ -n ${STUB_DEPS:-} ]] || printf '\\n%s\\n' "${import}" ${STUB_DEPS_ALSO:-}
    ;;
  "test -list")
    for name in ${STUB_GO_TARGETS:-FuzzLoad}; do
      [[ ! ${name} =~ $3 ]] || echo "${name}"
    done
    echo "ok  ${import} 0.01s"
    ;;
  "test -fuzz" | "test -race")
    if [[ -n ${STUB_SEEN:-} && $2 == -fuzz ]]; then
      name=${3#^} name=${name%$}
      cp -R . "${STUB_DIR}/seen-${name}"
      (cd "${STUB_SEEN}" && find . -path ./.git -prune -o ! -type d -print) \\
        | sort > "${STUB_DIR}/repository-${name}"
    fi
    mkdir -p "${cache}"
    [[ -z ${STUB_FINDS:-} ]] || cp "${STUB_FINDS}"/* "${cache}/"
    echo "fuzz: elapsed: 0s, gathering baseline coverage: 0/1 completed"
    echo "fuzz: elapsed: ${STUB_GO_ELAPSED:-3s}, execs: 9, new interesting: 1"
    echo "fuzz: elapsed: 6s, execs: 200 (33/sec), new interesting: 1 (total: 2)"
    if [[ -n ${STUB_GO_CRASH:-} && $2 == "${STUB_GO_CRASH_PASS:--fuzz}" &&
      " $* " == *" ^FuzzLoad$ "* ]]; then
      mkdir -p "${seeds}"
      if [[ -z ${STUB_GO_QUIET_CRASH:-} ]]; then
        echo "--- FAIL: FuzzLoad (0.02s)"
        echo "    --- FAIL: FuzzLoad (0.00s)"
        echo "        load_test.go:7: range forms disagree"
      fi
      for name in ${STUB_GO_CRASH}; do
        echo 'go test fuzz v1' > "${seeds}/${name}"
        echo "    Failing input written to testdata/fuzz/FuzzLoad/${name}"
      done
      echo "FAIL"
      echo "exit status 1"
      exit 1
    fi
    ;;
  "test -count=1")
    for ((i = 1; i <= ${STUB_MEASURE_LINES:-0}; i++)); do echo "replay line ${i}"; done
    [[ -z ${STUB_MEASURE_FAIL:-} ]] || exit 1
    for name in ${STUB_GO_CRASH:-}; do [[ ! -e ${seeds}/${name} ]] || exit 1; done
    n=$(grep -h '^raise' "${seeds}"/* 2> /dev/null | sort -u | wc -l | tr -d ' ')
    echo "$((10 + n))" > "${out}"
    ;;
  "tool cover")
    [[ -n ${STUB_NO_TOTAL:-} ]] \\
      || printf 'total:\\t(statements)\\t%s\\n' "${STUB_TOTAL:-$(< "${out}").0%}"
    ;;
  *) exit 1 ;;
esac
"""

FUZZ_MANIFEST = (
    '[package]\nname = "probe-fuzz"\nversion = "0.0.0"\n\n'
    '[[bin]]\nname = "parse_marker"\npath = "fuzz_targets/parse_marker.rs"\n'
)
SECOND_TARGET = '\n[[bin]]\nname = "parse_date"\npath = "fuzz_targets/parse_date.rs"\n'


GO_TEST = """\
package policy

import "testing"

func FuzzLoad(f *testing.F) {
\tf.Fuzz(func(t *testing.T, b []byte) {})
}
"""

SEEDS = "internal/policy/testdata/fuzz/FuzzLoad"

# The one finding a git that cannot answer ends a command with (#2453),
# up to git's own words.
GIT_GONE = "audit:go-fuzz: git could not list the tracked files (exit 128): fatal: "

# The second line of every finding about a figure that read nothing.
READS_NOTHING = "  measurement that reads nothing must not decide what the search keeps"


@pytest.fixture
def piped(monkeypatch: pytest.MonkeyPatch) -> Callable[[], io.BytesIO]:
    """Stand a block-buffered pipe in for stdout, as a CI log has it.

    The row calls it: pytest's capture takes stdout back between a
    fixture and its row.

    Returns:
        The call, which returns what has reached the pipe.

    """

    def pipe() -> io.BytesIO:
        raw = io.BytesIO()
        monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw))
        return raw

    return pipe


def subject(record: dict[str, object]) -> str:
    """Read a finding's subject.

    Returns:
        The subject.

    """
    return decoded.as_str(record["subject"], "subject")


def detail(record: dict[str, object]) -> list[str]:
    """Read a finding's detail lines.

    Returns:
        The lines.

    """
    lines = decoded.as_array(record["detail"], "detail")
    return [decoded.as_str(line, "a detail line") for line in lines]


# Each command by the task that runs it.
COMMANDS: dict[str, Callable[[list[str]], int]] = {
    "audit:fuzz": fuzz_search_rust.main,
    "audit:go-fuzz": fuzz_search_go.main,
}


@dataclass
class Ran:
    """What a command run in process returned and printed."""

    returncode: int
    stdout: str
    stderr: str


class SearchCase:
    """A planted repository, the stand-in tools and a stage, per row."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        env: support.Env,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        store: standins.Store,
    ) -> None:
        """Plant an empty repository and the stubs beside it."""
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.tmp = tmp_path
        self.tree = self.tmp / "tree"
        self.tree.mkdir()
        self.stage = self.tmp / "stage"
        self.finds = self.tmp / "finds"
        self.finds.mkdir()
        self.stubs = self.tmp / "stubs"
        sysroot = self.tmp / "sysroot"
        self.tools = sysroot / "lib" / "rustlib" / HOST / "bin"
        self.tools.mkdir(parents=True)
        for where, name, text in (
            (self.stubs, "cargo", CARGO),
            (self.stubs, "cargo-fuzz", CARGO_FUZZ),
            (self.stubs, "rustup", RUSTUP),
            (self.stubs, "rustc", RUSTC),
            (self.stubs, "go", GO),
            (self.tools, "llvm-cov", LLVM_COV),
        ):
            store.toolchain(where / name, text)
        environ = env()
        self.env = environ | {
            "ORG_FUZZ_CANDIDATES": str(self.stage),
            "ORG_FUZZ_SUMMARY": str(self.tmp / "summary.md"),
            "FUZZ_TOOLCHAIN": NIGHTLY,
            "FUZZ_SECONDS": "300",
            "RUSTUP_TOOLCHAIN": "stable",
            "PATH": f"{self.stubs}{os.pathsep}{environ.get('PATH', '')}",
            "STUB_DIR": str(self.tmp),
            "STUB_SYSROOT": str(sysroot),
            "GOCACHE": str(self.tmp / "gocache"),
        }
        self.git("init", "-q")

    def bare_path(self) -> str:
        """Name the stubs and the system's own directories alone.

        Returns:
            A PATH with no tool the stubs stand in for but theirs.

        """
        return os.pathsep.join((str(self.stubs), "/usr/bin", "/bin"))

    def git(self, *args: str) -> str:
        """Run git in the planted tree.

        Returns:
            Its standard output.

        """
        return subprocess.run(
            ["git", *args],
            cwd=self.tree,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def write(self, name: str, text: str) -> None:
        """Write and track a file in the tree."""
        path = self.tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.git("add", "--", name)

    def find(self, name: str, text: str) -> None:
        """Plant a file the search will find."""
        (self.finds / name).write_text(text)
        self.env["STUB_FINDS"] = str(self.finds)

    def rust(self) -> None:
        """Plant a fuzz member whose one target has one tracked seed."""
        self.write("Cargo.toml", '[workspace]\nmembers = ["fuzz"]\n')
        self.write("src/lib.rs", "pub fn f() {}\n")
        self.write("fuzz/Cargo.toml", FUZZ_MANIFEST)
        self.write("fuzz/fuzz_targets/parse_marker.rs", "#![no_main]\n")
        self.write("fuzz/corpus/parse_marker/seed", "seed")

    def rust_two(self) -> None:
        """Plant a fuzz crate with two targets, each with a tracked seed."""
        self.rust()
        self.write("fuzz/Cargo.toml", FUZZ_MANIFEST + SECOND_TARGET)
        self.write("fuzz/fuzz_targets/parse_date.rs", "#![no_main]\n")
        self.write("fuzz/corpus/parse_date/seed", "seed")
        self.env["STUB_TARGETS"] = "parse_marker parse_date"

    def searched(self) -> list[str]:
        """Read which Rust targets the search ran, in order.

        Returns:
            The target of each `cargo fuzz run … -max_total_time` call.

        """
        return [
            line.split(" ")[5]
            for line in self.log("cargo")
            if "-max_total_time" in line
        ]

    def go(self) -> None:
        """Plant a Go module with one fuzz target and one tracked seed."""
        self.write("go.mod", "module example.com/x\n")
        self.write("internal/policy/load_test.go", GO_TEST)
        self.write(f"{SEEDS}/seed", "go test fuzz v1\n")

    def propose(
        self, files: dict[str, str], links: dict[str, str] | None = None
    ) -> None:
        """Commit `files` on origin/fuzz-corpus, the tree back on its branch.

        The tree as planted is committed under them. Each `*.sh` is
        committed executable, and each of `links` a link to its target.
        """
        self.write("README.md", "x\n")
        self.git("commit", "-qm", "base")
        self.git("checkout", "-qb", "proposal")
        for name, text in files.items():
            self.write(name, text)
            if name.endswith(".sh"):
                (self.tree / name).chmod(0o755)
                self.git("add", "--", name)
        for name, target in (links or {}).items():
            (self.tree / name).symlink_to(target)
            self.git("add", "--", name)
        self.git("commit", "-qm", "p")
        self.git("update-ref", "refs/remotes/origin/fuzz-corpus", "HEAD")
        self.git("checkout", "-q", "-")

    def files(self) -> list[str]:
        """List the repository's files as `find` prints them, git's own aside.

        Returns:
            Each path from the tree's top, links included, sorted.

        """
        return sorted(
            f"./{path.relative_to(self.tree)}"
            for path in self.tree.rglob("*")
            if ".git" not in path.relative_to(self.tree).parts
            and (path.is_symlink() or not path.is_dir())
        )

    def enter(self, task: str) -> None:
        """Give the process the row's environment, in the tree, as `task`."""
        for name in set(os.environ) - set(self.env):
            self.monkeypatch.delenv(name)
        for name, value in self.env.items():
            self.monkeypatch.setenv(name, value)
        self.monkeypatch.setenv("MISE_TASK_NAME", task)
        self.monkeypatch.chdir(self.tree)
        self.capfd.readouterr()

    def call(self, task: str, run: Callable[[], object]) -> tuple[object, str, str]:
        """Call `run` in the tree as `task`.

        Returns:
            What it returned, and what it printed on stdout and stderr.

        """
        self.enter(task)
        got = run()
        out, err = self.capfd.readouterr()
        return got, out, err

    def caught(self, task: str, run: Callable[[], object]) -> tuple[object, str, str]:
        """Call a reader alone as `task`, as the search calls it.

        A refusal is written and a tool's failure left to its own words,
        as the search's catch does before it goes on.

        Returns:
            What it returned, None when it raised; and what it printed
            on stdout and stderr.

        """

        def going_on() -> object:
            try:
                return run()
            except findings.RefusedError as refused:
                refused.write()
            except subprocess.CalledProcessError:
                pass
            return None

        return self.call(task, going_on)

    def run_task(self, task: str, *argv: str) -> Ran:
        """Run a task's command in process in the planted tree, as the launcher ends it.

        Returns:
            Its status and output.

        """
        status, out, err = self.call(
            task, lambda: launcher.ended(lambda: COMMANDS[task](list(argv)))
        )
        assert isinstance(status, int)
        return Ran(status, out, err)

    def staged(self) -> list[str]:
        """List the stage's files by repository path.

        Returns:
            Each staged path, sorted; none when nothing was staged.

        """
        if not self.stage.exists():
            return []
        return sorted(
            str(p.relative_to(self.stage)) for p in self.stage.rglob("*") if p.is_file()
        )

    def log(self, tool: str) -> list[str]:
        """Read what a stand-in tool was handed.

        Returns:
            Its log lines, none when it was never called.

        """
        path = self.tmp / f"{tool}.log"
        return path.read_text().splitlines() if path.exists() else []

    def recorded(self) -> list[dict[str, object]]:
        """Read the findings the run recorded, in order.

        Returns:
            Each record; none when nothing was recorded.

        """
        path = self.tmp / "findings.jsonl"
        if not path.exists():
            return []
        return [
            decoded.as_object(decoded.load_json(line), "a finding")
            for line in path.read_bytes().splitlines()
        ]

    def crashes(self, task: str) -> list[dict[str, object]]:
        """Run `task`, recording its findings, and keep its crash findings.

        Returns:
            The findings whose subject is a staged crash- path.

        """
        self.env["ORG_FINDINGS"] = str(self.tmp / "findings.jsonl")
        self.result = self.run_task(task)
        return [r for r in self.recorded() if "/crash-" in subject(r)]

    def measured(
        self, task: str, run: Callable[[Path], str | None]
    ) -> tuple[str | None, str]:
        """Measure once in the tree, its replay logged beside the stubs.

        Returns:
            The figure, and what was printed on stderr.

        """
        log = self.tmp / "measure.log"
        got, out, err = self.caught(task, lambda: run(log))
        assert not out
        assert got is None or isinstance(got, str)
        return got, err


def ticking(monkeypatch: pytest.MonkeyPatch, step: float) -> None:
    """Give the search a clock of its own: each read of it is `step` seconds on.

    It starts well past 0, so a stamp is right only as the time since the
    search began, and it never depends on how loaded the machine is.
    """
    clock = itertools.count(1000.0, step)
    own = types.SimpleNamespace(monotonic=lambda: next(clock))
    monkeypatch.setattr(fuzz_search, "time", own)


@pytest.fixture
def search_case(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> SearchCase:
    """Give each row its own SearchCase.

    Returns:
        The row's SearchCase.

    """
    return SearchCase(
        tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd, store=store
    )


def test_only_the_find_that_raises_the_figure_is_staged(
    search_case: SearchCase,
) -> None:
    """Two finds, one raising the figure: only it is staged (#1897 item 2).

    Against the body before #1897, the search was handed no finds
    directory and staged nothing, so this row fails there.
    """
    # The start, then INITED at 7.5s and NEW at 15s.
    ticking(search_case.monkeypatch, 7.5)
    search_case.rust()
    search_case.find("aaa-flat", "flat")
    search_case.find("bbb-raise", "raise me")
    before = search_case.git("ls-files", "-s", "fuzz/corpus/parse_marker")
    status = search_case.git("status", "--porcelain", "--untracked-files=all", "fuzz")
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 0, result.stderr
    assert search_case.staged() == ["fuzz/corpus/parse_marker/bbb-raise"]
    assert (
        "- `parse_marker` (fuzz-parse-marker): corpus 10% to 11%, 1 input(s)"
        " kept, 0 crash(es); last new coverage at 15s of 300s\n"
    ) in result.stdout
    assert "audit:fuzz: all targets ran 300s clean under ASan" in result.stdout
    assert "staged under" not in result.stdout
    # The nightly is checked, then searched and merged with.
    assert [
        "toolchain list",
        f"component list --installed --toolchain {NIGHTLY}",
    ] == search_case.log("rustup")
    runs = [c for c in search_case.log("cargo-toolchain") if " fuzz run " in c]
    assert ["merge" if "-merge=1" in c else "search" for c in runs] == [
        "search",
        "merge",
    ]
    for call in runs:
        assert call.startswith(f"{NIGHTLY} fuzz run -s address --careful "), call
    assert (
        (search_case.tmp / "summary.md")
        .read_text()
        .startswith("- `parse_marker` (fuzz-parse-marker): corpus 10% to 11%")
    )
    # The tracked corpus is byte-identical, and nothing was added to it.
    assert before == search_case.git("ls-files", "-s", "fuzz/corpus/parse_marker")
    assert status == search_case.git(
        "status", "--porcelain", "--untracked-files=all", "fuzz"
    )
    corpus = search_case.tree / "fuzz/corpus/parse_marker"
    names: list[str] = sorted(path.name for path in corpus.iterdir())
    assert names == ["seed"]
    # The search wrote into a scratch finds/ handed first, never the tree.
    search = next(
        line for line in search_case.log("cargo") if "-max_total_time" in line
    )
    assert "fuzz/corpus" not in search
    assert search.split(" ")[6].endswith("/finds"), search
    assert not any("cmin" in line for line in search_case.log("cargo"))
    # The measurement's build directory is the compiler's own (#1877).
    coverage = next(
        c for c in search_case.log("cargo") if c.startswith("fuzz coverage")
    )
    assert re.search(r"/tree/target/coverage-[0-9a-f]{16} parse_marker ", coverage)
    # A fuzz/coverage the measurement made is gone.
    assert not (search_case.tree / "fuzz/coverage").exists()


def fuzz_run_flags(case: SearchCase, platform: str, had: str | None) -> list[str]:
    """Search on `platform`, the caller's RUSTFLAGS being `had`, unset at None.

    Returns:
        What each `cargo fuzz run` had as RUSTFLAGS: the search's, then
        the merge's.

    """
    case.monkeypatch.setattr(sys, "platform", platform)
    case.rust()
    if had is not None:
        case.env["RUSTFLAGS"] = had
    result = case.run_task("audit:fuzz")
    assert result.returncode == 0, result.stderr
    run = "fuzz run: "
    lines = case.log("cargo-rustflags")
    return [line.removeprefix(run) for line in lines if line.startswith(run)]


@pytest.mark.parametrize(
    ("had", "want"),
    [
        (None, "-Clink-arg=-Wl,-z,nostart-stop-gc"),
        ("", "-Clink-arg=-Wl,-z,nostart-stop-gc"),
        (
            "-Dwarnings --cfg x",
            "-Dwarnings --cfg x -Clink-arg=-Wl,-z,nostart-stop-gc",
        ),
    ],
)
def test_on_linux_every_fuzz_run_keeps_its_coverage_tables(
    search_case: SearchCase, had: str | None, want: str
) -> None:
    """The search and the merge link with it, after the caller's flags (#3132)."""
    assert fuzz_run_flags(search_case, "linux", had) == [want, want]


@pytest.mark.parametrize(
    ("had", "kept"),
    [(None, []), ("", []), ("-Dwarnings --cfg x", ["-Dwarnings --cfg x"])],
)
def test_on_macos_every_fuzz_run_names_the_coverage_hooks(
    search_case: SearchCase, had: str | None, kept: list[str]
) -> None:
    """The hooks after the caller's flags, and no ELF setting (#3132, #3353)."""
    hooks = [f"-Clink-arg=-Wl,-U,{hook}" for hook in fuzz_corpus.COVERAGE_HOOKS]
    want = " ".join([*kept, *hooks])
    assert fuzz_run_flags(search_case, "darwin", had) == [want, want]


@pytest.mark.parametrize(
    ("task", "argv", "started"),
    [
        ("audit:fuzz", [], {"fuzz run", "fuzz coverage"}),
        ("audit:fuzz", ["build"], {"fuzz build", "fuzz coverage"}),
        (
            "audit:go-fuzz",
            [],
            {"test -list", "test -fuzz", "test -race", "test -count=1"},
        ),
    ],
)
def test_what_runs_a_target_is_given_no_repository(
    search_case: SearchCase, task: str, argv: list[str], started: set[str]
) -> None:
    """Every search, merge, replay and listing: git's variables name none (#3943)."""
    search_case.rust()
    search_case.go()
    result = search_case.run_task(task, *argv)
    assert result.returncode == 0, result.stderr
    tool = "go-git" if task == "audit:go-fuzz" else "cargo-git"
    calls = [line.split(": ", 1) for line in search_case.log(tool)]
    given = {(call, names) for call, names in calls if call in started}
    assert given == {(call, " ".join(NO_REPOSITORY.values())) for call in started}


def test_every_search_build_takes_the_belt_s_profile(search_case: SearchCase) -> None:
    """A caller's fat LTO reaches no search, merge or measurement (#3163)."""
    search_case.rust()
    search_case.env["CARGO_PROFILE_RELEASE_LTO"] = "fat"
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 0, result.stderr
    profile = " ".join(f"{k}={v}" for k, v in sorted(fuzz_corpus.RELEASE.items()))
    built = [
        line
        for line in search_case.log("cargo-profile")
        if line.startswith(("fuzz run:", "fuzz coverage:"))
    ]
    assert built == [
        f"fuzz run: {profile}",
        f"fuzz run: {profile}",
        f"fuzz coverage: {profile}",
    ]


# What the search's runners start from (#3530).
def test_the_build_is_the_search_s_and_its_measurement_s(
    search_case: SearchCase,
) -> None:
    """Each call is the search's own, flag for flag, so cargo builds it once."""
    search_case.monkeypatch.setattr(sys, "platform", "linux")
    search_case.rust_two()
    result = search_case.run_task("audit:fuzz", "build")
    assert (result.returncode, result.stderr) == (0, "")
    assert result.stdout == (
        "audit:fuzz: parse_marker built, and its corpus reaches 10%\n"
        "audit:fuzz: parse_date built, and its corpus reaches 10%\n"
    )
    assert [c for c in search_case.log("cargo-toolchain") if " fuzz build " in c] == [
        f"{NIGHTLY} fuzz build -s address --careful {target}"
        for target in ("parse_marker", "parse_date")
    ]
    assert search_case.searched() == []
    assert search_case.staged() == []

    def made() -> dict[str, set[str]]:
        """Read what decided each kind of build, a build's and a run's as one.

        Returns:
            By log and subcommand, each distinct environment or call.

        """
        out: dict[str, set[str]] = {}
        for log in ("cargo-rustflags", "cargo-profile"):
            for line in search_case.log(log):
                call, _, rest = line.partition(":")
                kind = call.replace("fuzz build", "fuzz run")
                out.setdefault(f"{log} {kind}", set()).add(rest)
        # A replay's call, up to the corpus, which is each run's own scratch.
        out["coverage"] = {
            line.rpartition(" ")[0]
            for line in search_case.log("cargo-toolchain")
            if " fuzz coverage " in line
        }
        return out

    kept = made()
    assert all(
        len(kept[f"{log} fuzz run"]) == 1
        for log in ("cargo-rustflags", "cargo-profile")
    )
    searched = search_case.run_task("audit:fuzz")
    assert searched.returncode == 0, searched.stderr
    assert search_case.searched() == ["parse_marker", "parse_date"]
    assert made() == kept


def test_a_build_that_fails_is_named_and_ends_the_command(
    search_case: SearchCase,
) -> None:
    """The first target that does not build is red, so nothing is kept."""
    search_case.rust_two()
    search_case.env["STUB_BUILD_FAIL"] = "1"
    result = search_case.run_task("audit:fuzz", "build")
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.endswith("parse_marker: cargo fuzz build failed (above)\n")
    assert not [c for c in search_case.log("cargo") if "coverage" in c]


def test_a_measurement_s_build_that_fails_is_red(search_case: SearchCase) -> None:
    """The replay's own refusal, naming the target's leg."""
    search_case.rust()
    search_case.env["STUB_MEASURE_FAIL"] = "1"
    result = search_case.run_task("audit:fuzz", "build")
    assert result.returncode == 1
    assert "fuzz-parse-marker: cargo fuzz coverage failed replaying" in result.stderr


def test_a_build_s_measurement_a_tool_ends_is_red(search_case: SearchCase) -> None:
    """llvm-cov's own words, and the target named after them (#3664)."""
    search_case.rust()
    search_case.env["STUB_EXPORT_FAIL"] = "1"
    result = search_case.run_task("audit:fuzz", "build")
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr.endswith(
        "error: planted\n"
        "audit:fuzz: parse_marker: its corpus could not be measured (above)\n"
    )


def test_a_run_that_finds_nothing_stages_nothing(search_case: SearchCase) -> None:
    """No find, no crash: the stage holds no file to upload."""
    search_case.rust()
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 0, result.stderr
    assert search_case.staged() == []
    assert "corpus 10% to 10%, 0 input(s) kept, 0 crash(es)" in result.stdout


@pytest.mark.parametrize(
    ("task", "find"),
    [
        ("audit:fuzz", "fuzz/corpus/parse_marker/bbb-raise"),
        ("audit:go-fuzz", f"{SEEDS}/bbb-raise"),
    ],
)
def test_a_local_run_says_where_it_staged(
    search_case: SearchCase, task: str, find: str
) -> None:
    """With no ORG_FUZZ_CANDIDATES the stage is scratch, and the run names it."""
    if task == "audit:fuzz":
        search_case.rust()
    else:
        search_case.go()
    search_case.find("bbb-raise", "raise me")
    del search_case.env["ORG_FUZZ_CANDIDATES"]
    del search_case.env["ORG_FUZZ_SUMMARY"]
    result = search_case.run_task(task)
    assert result.returncode == 0, result.stderr
    said = re.search(rf"^{task}: staged under (.+)$", result.stdout, re.MULTILINE)
    assert said, result.stdout
    staged = Path(said.group(1)) / find
    assert staged.read_text() == "raise me"
    assert not (search_case.tmp / "summary.md").exists()


@pytest.mark.parametrize("task", ["audit:fuzz", "audit:go-fuzz"])
def test_a_summary_that_cannot_be_written_is_red(
    task: str, search_case: SearchCase
) -> None:
    """A clean search whose summary is lost exits 1 through the launcher (#2280).

    The summary is the corpus proposal's body (#1899): a line that
    cannot be written is a finding, and the launcher makes it red.
    """
    if task == "audit:fuzz":
        search_case.rust()
    else:
        search_case.go()
    blocker = search_case.tmp / "not-a-directory"
    blocker.write_text("")
    named = blocker / "summary.md"
    search_case.env["ORG_FUZZ_SUMMARY"] = str(named)
    ran = search_case.run_task(task)
    assert ran.returncode == 1, ran.stderr
    assert f"{task}: could not write the summary to {named}\n" in ran.stderr


def test_a_fuzz_crate_whose_corpus_was_pre_existing_keeps_its_coverage(
    search_case: SearchCase,
) -> None:
    """A fuzz/coverage the measurement did not make is left in place."""
    search_case.rust()
    kept = search_case.tree / "fuzz/coverage/keep"
    kept.parent.mkdir(parents=True)
    kept.write_text("mine")
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 0, result.stderr
    assert kept.read_text() == "mine"


def test_each_target_prints_its_figure_once(search_case: SearchCase) -> None:
    """`<leg>: corpus reaches <percent>% of the lines it links` (#2090).

    Information only: the run is green whatever the figure.
    """
    search_case.rust_two()
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 0, result.stderr
    printed = [line for line in result.stderr.splitlines() if "corpus reaches" in line]
    assert printed == [
        "fuzz-parse-marker: corpus reaches 10% of the lines it links",
        "fuzz-parse-date: corpus reaches 10% of the lines it links",
    ]


def test_a_crash_is_staged_into_the_corpus_and_the_run_is_red(
    search_case: SearchCase,
) -> None:
    """A crash- file libFuzzer wrote is staged in fuzz/corpus/<target>/."""
    search_case.rust()
    search_case.env["STUB_CRASH"] = "crash-0badc0de"
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    assert search_case.staged() == ["fuzz/corpus/parse_marker/crash-0badc0de"]
    assert (
        "audit:fuzz: fuzz/corpus/parse_marker/crash-0badc0de: parse_marker failed;"
        in result.stderr
    )
    assert "failing target(s)" not in result.stderr
    # What it found besides the crash is still merged and measured.
    assert any("-merge=1" in line for line in search_case.log("cargo"))
    assert "1 crash(es)" in result.stdout
    assert "clean under ASan" not in result.stdout


def test_an_artifact_from_before_the_run_is_not_staged(search_case: SearchCase) -> None:
    """A crash- file already in fuzz/artifacts is an older run's, not this one's."""
    search_case.rust()
    old = search_case.tree / "fuzz/artifacts/parse_marker"
    old.mkdir(parents=True)
    (old / "crash-aaa").write_text("boom")
    (old / "slow-unit-1").write_text("slow")
    search_case.env["STUB_CRASH"] = "crash-new slow-unit-2"
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    assert search_case.staged() == ["fuzz/corpus/parse_marker/crash-new"]


def test_a_search_that_fails_with_no_crash_is_named(search_case: SearchCase) -> None:
    """The closing finding is the only one: a search that did not run keeps nothing.

    What stopped the search stops the merge too, whose finding would
    then stand where the cause belongs (#3163).
    """
    search_case.rust()
    search_case.env |= {"STUB_SEARCH_FAIL": "1", "STUB_MERGE_FAIL": "1"}
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    assert result.stderr == (
        "audit:fuzz: failing target(s): parse_marker\n"
        "  each failed with no crash staged; the output above says why\n"
    )
    assert search_case.searched() == ["parse_marker"]
    assert not any("-merge=1" in line for line in search_case.log("cargo"))


def test_a_crash_that_cannot_be_staged_is_named(search_case: SearchCase) -> None:
    """A stage that cannot be written is red, naming the target's step."""
    search_case.rust()
    search_case.env["STUB_CRASH"] = "crash-abc crash-def"
    (search_case.stage / "fuzz").mkdir(parents=True)
    (search_case.stage / "fuzz/corpus").write_text("a file")
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    for name in ("crash-abc", "crash-def"):
        assert (
            f"audit:fuzz: could not stage fuzz/artifacts/parse_marker/{name} at"
            f" fuzz/corpus/parse_marker/{name}"
        ) in result.stderr
    assert (
        "audit:fuzz: failing target(s): parse_marker(stage) parse_marker(stage)"
        " parse_marker\n"
    ) in result.stderr


def test_a_proposal_feeds_the_base_but_its_crash_does_not(
    search_case: SearchCase,
) -> None:
    """origin/fuzz-corpus's corpus file is in base/, its crash- file is not."""
    search_case.rust()
    corpus = "fuzz/corpus/parse_marker"
    search_case.propose({
        f"{corpus}/proposed": "raise proposed",
        f"{corpus}/crash-old": "boom",
        f"{corpus}/seed": "changed seed",
        f"{corpus}/deeper/x": "raise deeper",
        f"{corpus}/bad name": "raise bad",
    })
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 0, result.stderr
    base = next(line for line in search_case.log("cargo") if line.startswith("base: "))
    assert base == "base: proposed seed "
    # Measured against the tracked corpus, and `proposed` judged again.
    assert "corpus 10% to 11%, 1 input(s) kept" in result.stdout
    assert search_case.staged() == ["fuzz/corpus/parse_marker/proposed"]


# Each language's task, and the directory its planted target's corpus is in.
JUDGED = [("audit:fuzz", "fuzz/corpus/parse_marker"), ("audit:go-fuzz", SEEDS)]


def planted(case: SearchCase, task: str) -> None:
    """Plant the tree a task searches."""
    if task == "audit:fuzz":
        case.rust()
    else:
        case.go()


@pytest.mark.parametrize(("task", "corpus"), JUDGED)
def test_an_old_proposal_s_input_that_no_longer_raises_the_figure_is_not_staged(
    search_case: SearchCase, task: str, corpus: str
) -> None:
    """Judged again against the tracked corpus on today's tree (#3257)."""
    planted(search_case, task)
    search_case.propose({f"{corpus}/flat": "flat\n"})
    result = search_case.run_task(task)
    assert result.returncode == 0, result.stderr
    assert "1 candidate(s)\n" in result.stderr
    assert search_case.staged() == []


@pytest.mark.parametrize(("task", "corpus"), JUDGED)
def test_an_old_input_that_still_raises_it_is_staged_before_the_finds(
    search_case: SearchCase, task: str, corpus: str
) -> None:
    """A find reaching the same line, first by name, is judged after it."""
    planted(search_case, task)
    search_case.propose({
        f"{corpus}/yyy-old": "raise one\n",
        f"{corpus}/zzz-old": "raise one\n",
    })
    search_case.find("aaa-new", "raise one\n")
    search_case.find("bbb-new", "raise two\n")
    result = search_case.run_task(task)
    assert result.returncode == 0, result.stderr
    assert "4 candidate(s)\n" in result.stderr
    assert search_case.staged() == [f"{corpus}/bbb-new", f"{corpus}/yyy-old"]
    assert (search_case.stage / corpus / "yyy-old").read_text() == "raise one\n"


@pytest.mark.parametrize(("task", "corpus"), JUDGED)
def test_a_file_the_default_branch_has_since_removed_is_not_read_as_proposed(
    search_case: SearchCase, task: str, corpus: str
) -> None:
    """The branch was cut from a tree that held it, and did not add it (#3257)."""
    planted(search_case, task)
    search_case.write(f"{corpus}/removed", "raise removed\n")
    search_case.propose({f"{corpus}/added": "raise added\n"})
    search_case.git("rm", "-q", f"{corpus}/removed")
    search_case.git("commit", "-qm", "remove it")
    result = search_case.run_task(task)
    assert result.returncode == 0, result.stderr
    assert "1 candidate(s)\n" in result.stderr
    assert search_case.staged() == [f"{corpus}/added"]


@pytest.mark.parametrize(("task", "corpus"), JUDGED)
def test_a_find_named_as_an_old_input_is_that_input(
    search_case: SearchCase, task: str, corpus: str
) -> None:
    """One candidate, not two: the search found again what was proposed."""
    planted(search_case, task)
    search_case.propose({f"{corpus}/same": "raise one\n"})
    search_case.find("same", "raise one\n")
    result = search_case.run_task(task)
    assert result.returncode == 0, result.stderr
    assert "1 candidate(s)\n" in result.stderr
    assert search_case.staged() == [f"{corpus}/same"]


@pytest.mark.parametrize("task", ["audit:fuzz", "audit:go-fuzz"])
def test_a_target_that_judged_and_kept_nothing_leaves_its_summary_file(
    search_case: SearchCase, task: str
) -> None:
    """The file is the target's word that its old proposal was judged (#3257)."""
    planted(search_case, task)
    result = search_case.run_task(task)
    assert result.returncode == 0, result.stderr
    assert search_case.staged() == []
    said = (search_case.tmp / "summary.md").read_text()
    assert "0 input(s) kept, 0 crash(es)" in said


def test_a_corpus_that_cannot_be_copied_is_named(search_case: SearchCase) -> None:
    """A tracked seed missing from disk: the copy is red, naming the file."""
    search_case.rust()
    (search_case.tree / "fuzz/corpus/parse_marker/seed").unlink()
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    assert (
        "audit:fuzz: could not copy fuzz/corpus/parse_marker/seed out of the tree"
    ) in result.stderr
    assert "audit:fuzz: failing target(s): parse_marker(corpus)" in result.stderr
    assert search_case.searched() == []


def test_a_target_with_no_seed_has_nothing_to_merge(search_case: SearchCase) -> None:
    """No tracked seed, no corpus to merge into: the merge step is named."""
    search_case.rust()
    search_case.git("rm", "-qf", "fuzz/corpus/parse_marker/seed")
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    assert result.stderr.endswith(
        "audit:fuzz: failing target(s): parse_marker(merge)\n"
        "  each failed with no crash staged; the output above says why\n"
    )


def test_a_tree_git_cannot_list_is_the_one_error(search_case: SearchCase) -> None:
    """Outside a repository the corpus copy raises git's refusal."""
    search_case.enter("audit:fuzz")
    search_case.monkeypatch.chdir(search_case.tmp)
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not list the tracked files \(exit 128\): fatal: ",
    ):
        fuzz_corpus.copy("parse_marker", search_case.tmp / "base")
    assert search_case.capfd.readouterr() == ("", "")


def test_cache_finds_are_staged_under_the_package_testdata(
    search_case: SearchCase,
) -> None:
    """The raising cache file is staged, and the flat one is not."""
    search_case.go()
    search_case.find("aaa-flat", "go test fuzz v1\nflat\n")
    search_case.find("bbb-raise", "raise\n")
    status = search_case.git("status", "--porcelain", "--untracked-files=all")
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 0, result.stderr
    assert [f"{SEEDS}/bbb-raise"] == search_case.staged()
    assert (
        "- `FuzzLoad` in example.com/x/internal/policy (fuzz-internal-policy-load):"
        " corpus 10.0% to 11.0%, 1 input(s) kept, 0 crash(es)"
    ) in result.stdout
    assert (
        "audit:go-fuzz: 1 target(s) ran 150s plain and 150s raced, clean"
        in result.stdout
    )
    assert (
        "fuzz-internal-policy-load: corpus reaches 10.0% of the lines it links\n"
        in result.stderr
    )
    # The finds never reached the repository: only the tracked seed is there.
    assert status == search_case.git("status", "--porcelain", "--untracked-files=all")


def test_a_go_proposal_is_measured_and_never_in_the_repository(
    search_case: SearchCase,
) -> None:
    """The proposed seed is in the copy; the repository is as it was, mid-pass too.

    The figure starts from the tracked seeds, and the proposed one, still
    raising it, is staged again (#3257).

    A run killed during a pass leaves the repository as the pass found it
    (#3085).
    """
    search_case.go()
    search_case.propose({f"{SEEDS}/proposed": "raise\n"})
    search_case.env["STUB_SEEN"] = str(search_case.tree)
    before = search_case.files()
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 0, result.stderr
    assert "corpus 10.0% to 11.0%, 1 input(s) kept" in result.stdout
    assert search_case.staged() == [f"{SEEDS}/proposed"]
    during = (search_case.tmp / "repository-FuzzLoad").read_text().splitlines()
    assert sorted(during) == before
    assert search_case.files() == before
    seen = search_case.tmp / "seen-FuzzLoad" / SEEDS
    assert sorted(p.name for p in seen.iterdir()) == ["proposed", "seed"]


def test_a_go_proposal_that_fails_partway_leaves_nothing(
    search_case: SearchCase,
) -> None:
    """One seed written and the next refused: red, the repository as it was (#3085)."""
    search_case.go()
    search_case.propose({f"{SEEDS}/aaa": "raise\n", f"{SEEDS}/bbb": "raise\n"})
    # Absent to `Path.exists`, and no write goes through it.
    (search_case.tree / SEEDS / "bbb").symlink_to("absent/seed")
    search_case.git("add", "--", f"{SEEDS}/bbb")
    before = search_case.files()
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    assert result.stderr == (
        f"audit:go-fuzz: could not write {SEEDS}/bbb from origin/fuzz-corpus\n"
        "audit:go-fuzz: failing target(s):"
        " example.com/x/internal/policy.FuzzLoad(corpus)\n"
        "  each failed with no input staged; the output above says why\n"
    )
    assert search_case.files() == before
    assert not any(c.startswith("test -fuzz") for c in search_case.log("go"))


def test_the_copy_is_the_tracked_files_as_they_stand(search_case: SearchCase) -> None:
    """An edit and a link are in the copy; a deleted or untracked file is not."""
    search_case.go()
    search_case.write("gone.go", "package x\n")
    (search_case.tree / "link").symlink_to("absent/file")
    search_case.git("add", "--", "link")
    search_case.git("commit", "-qm", "base")
    (search_case.tree / "go.mod").write_text("module example.com/x // edited\n")
    (search_case.tree / "gone.go").unlink()
    (search_case.tree / "loose.go").write_text("package x\n")
    search_case.env["STUB_SEEN"] = str(search_case.tree)
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 0, result.stderr
    seen = search_case.tmp / "seen-FuzzLoad"
    names = {str(p.relative_to(seen)) for p in seen.rglob("*") if not p.is_dir()}
    assert names == {"go.mod", "internal/policy/load_test.go", f"{SEEDS}/seed", "link"}
    assert (seen / "go.mod").read_text() == "module example.com/x // edited\n"
    assert (seen / "link").readlink() == Path("absent/file")


def test_a_target_s_copy_holds_no_other_target_s_proposal(
    search_case: SearchCase,
) -> None:
    """Go replays a package's every seed, so the second target gets its own copy."""
    search_case.go()
    search_case.propose({f"{SEEDS}/proposed": "raise\n"})
    search_case.env |= {
        "STUB_GO_TARGETS": "FuzzLoad FuzzOther",
        "STUB_SEEN": str(search_case.tree),
    }
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 0, result.stderr
    held = [
        (search_case.tmp / f"seen-{name}" / SEEDS / "proposed").exists()
        for name in ("FuzzLoad", "FuzzOther")
    ]
    assert held == [True, False]


def test_a_file_that_cannot_be_copied_is_named(search_case: SearchCase) -> None:
    """A tracked file that is a directory on disk: each target is named, not run."""
    search_case.go()
    search_case.write("held", "a file\n")
    (search_case.tree / "held").unlink()
    (search_case.tree / "held").mkdir()
    search_case.env["STUB_GO_TARGETS"] = "FuzzLoad FuzzOther"
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    assert result.stderr == (
        "audit:go-fuzz: could not copy held to search it\n"
        "audit:go-fuzz: could not copy held to search it\n"
        "audit:go-fuzz: failing target(s):"
        " example.com/x/internal/policy.FuzzLoad(copy)"
        " example.com/x/internal/policy.FuzzOther(copy)\n"
        "  each failed with no input staged; the output above says why\n"
    )
    assert not any(c.startswith("test -fuzz") for c in search_case.log("go"))


def test_no_pass_runs_in_the_repository_or_the_callers_cache(
    search_case: SearchCase,
) -> None:
    """The passes and the measurement run in the copy, on the run's own cache."""
    search_case.go()
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 0, result.stderr
    calls = [c.split(" ", 1) for c in search_case.log("go-dir")]
    repository = next(where for where, call in calls if call == "list ./...")
    search = ("test -fuzz", "test -race", "test -count=1", "list -deps", "tool cover")
    searched = {where for where, call in calls if call.startswith(search)}
    assert len(searched) == 1, calls
    assert repository not in searched
    caches = {c.split(" ", 1)[0] for c in search_case.log("go-cache")}
    assert len(caches) == 1, caches
    assert search_case.env["GOCACHE"] not in caches
    # Both go with the run.
    assert not any(Path(gone).exists() for gone in searched | caches)


def test_a_relative_path_is_read_from_the_repository(search_case: SearchCase) -> None:
    """The stage, the summary and the findings, though the search runs in a copy."""
    search_case.go()
    search_case.env |= {
        "ORG_FUZZ_CANDIDATES": "../stage",
        "ORG_FUZZ_SUMMARY": "../summary.md",
        "ORG_FINDINGS": "../findings.jsonl",
        "STUB_GO_CRASH": "feedface",
    }
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    crash = f"{SEEDS}/crash-feedface"
    assert search_case.staged() == [crash]
    assert "- `FuzzLoad` in" in (search_case.tmp / "summary.md").read_text()
    assert [subject(r) for r in search_case.recorded()] == [crash]


def test_a_failing_input_is_staged_renamed_crash(search_case: SearchCase) -> None:
    """Go's failing input is staged as crash-<name> and the run is red."""
    search_case.go()
    search_case.env["STUB_GO_CRASH"] = "feedface"
    # An untracked file among the seeds before the run is not Go's.
    (search_case.tree / SEEDS / "0000").write_text("go test fuzz v1\n")
    status = search_case.git("status", "--porcelain", "--untracked-files=all")
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    assert [f"{SEEDS}/crash-feedface"] == search_case.staged()
    assert (
        f"audit:go-fuzz: {SEEDS}/crash-feedface: FuzzLoad in"
        " example.com/x/internal/policy failed;"
    ) in result.stderr
    assert "failing target(s)" not in result.stderr
    assert ", clean" not in result.stdout
    # Written in the copy, never in the repository.
    assert status == search_case.git("status", "--porcelain", "--untracked-files=all")


def test_a_go_input_that_cannot_be_staged_is_named(search_case: SearchCase) -> None:
    """The failing input stays among the copy's seeds, and its step is named."""
    search_case.go()
    search_case.env["STUB_GO_CRASH"] = "beefcafe feedface"
    search_case.stage.mkdir()
    (search_case.stage / "internal").write_text("a file")
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    for name in ("beefcafe", "feedface"):
        assert (
            f"audit:go-fuzz: could not stage {SEEDS}/{name} at {SEEDS}/crash-{name}"
        ) in result.stderr
    assert (
        "audit:go-fuzz: failing target(s):"
        " example.com/x/internal/policy.FuzzLoad(stage)"
        " example.com/x/internal/policy.FuzzLoad(stage)"
        " example.com/x/internal/policy.FuzzLoad(plain)"
        " example.com/x/internal/policy.FuzzLoad(measure)"
    ) in result.stderr


def test_a_rust_crash_names_its_input_and_quotes_the_panic(
    search_case: SearchCase,
) -> None:
    """The finding holds the target, the staged path and the panic.

    Before #2120 the only finding was `failing target(s):` with a
    placeholder path, so this row fails there.
    """
    search_case.rust()
    search_case.env["STUB_CRASH"] = "crash-abc"
    found = search_case.crashes("audit:fuzz")
    assert search_case.result.returncode == 1, search_case.result.stdout
    assert len(found) == 1, search_case.result.stderr
    crash = found[0]
    assert crash["subject"] == "fuzz/corpus/parse_marker/crash-abc"
    assert crash["message"] == (
        "parse_marker failed; its input is staged at"
        " fuzz/corpus/parse_marker/crash-abc for repo-deep-tests.yml to propose;"
        " replay it with: cargo fuzz run parse_marker"
        " fuzz/artifacts/parse_marker/crash-abc -- -timeout=9"
    )
    # Unstamped, from the panic to the SUMMARY line and no further.
    assert detail(crash) == [
        "thread '<unnamed>' panicked at src/lib.rs:7:3:",
        "range forms disagree",
        "==1== ERROR: libFuzzer: deadly signal",
        "SUMMARY: libFuzzer: deadly signal",
    ]
    panic = "  thread '<unnamed>' panicked at src/lib.rs:7:3:"
    assert panic in search_case.result.stderr
    assert "failing target(s)" not in search_case.result.stderr


def test_an_input_past_the_limit_is_kept_as_a_crash_is(search_case: SearchCase) -> None:
    """Red, its `timeout-` input staged and libFuzzer's words quoted (#3909).

    Before it the search gave no limit, libFuzzer's own is twenty minutes,
    and a target that slept this long on one input ran clean.
    """
    search_case.rust()
    search_case.env["STUB_SLOW"] = "9"
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    kept = "fuzz/corpus/parse_marker/timeout-02aa629c"
    assert search_case.staged() == [kept]
    assert (search_case.stage / kept).read_bytes() == b"S"
    assert result.stderr.startswith(
        f"audit:fuzz: {kept}: parse_marker failed; its input is staged at {kept} for"
        " repo-deep-tests.yml to propose; replay it with: cargo fuzz run parse_marker"
        " fuzz/artifacts/parse_marker/timeout-02aa629c -- -timeout=9\n"
        "  ==1== ERROR: libFuzzer: timeout after 9 seconds\n"
        "  SUMMARY: libFuzzer: timeout\n"
    )


def test_an_input_under_the_limit_is_no_finding(search_case: SearchCase) -> None:
    """One second less, and the search runs clean."""
    search_case.rust()
    search_case.env["STUB_SLOW"] = "8"
    result = search_case.run_task("audit:fuzz")
    assert (result.returncode, search_case.staged()) == (0, []), result.stderr


def test_two_rust_crashes_are_two_findings(search_case: SearchCase) -> None:
    """One finding per staged crash, each naming its own input."""
    search_case.rust()
    search_case.env["STUB_CRASH"] = "crash-abc crash-def"
    found = search_case.crashes("audit:fuzz")
    assert search_case.result.returncode == 1, search_case.result.stdout
    assert sorted(subject(r) for r in found) == [
        "fuzz/corpus/parse_marker/crash-abc",
        "fuzz/corpus/parse_marker/crash-def",
    ]
    assert "0 input(s) kept, 2 crash(es);" in search_case.result.stdout


def test_two_go_crashes_are_two_findings_quoting_go(search_case: SearchCase) -> None:
    """Each failing input is its own finding, with Go's failure lines."""
    search_case.go()
    search_case.env["STUB_GO_CRASH"] = "beefcafe feedface"
    found = search_case.crashes("audit:go-fuzz")
    assert search_case.result.returncode == 1, search_case.result.stdout
    assert [f"{SEEDS}/crash-beefcafe", f"{SEEDS}/crash-feedface"] == sorted(
        subject(r) for r in found
    )
    crash = next(r for r in found if r["subject"] == f"{SEEDS}/crash-feedface")
    assert (
        "FuzzLoad in example.com/x/internal/policy failed; its input is staged"
        f" at {SEEDS}/crash-feedface for repo-deep-tests.yml to propose;"
        " replay it, once proposed, with: go test -run=FuzzLoad/crash-feedface"
        " example.com/x/internal/policy"
    ) == crash["message"]
    # Go's own lines, from `--- FAIL: ` to the package's `FAIL`.
    assert detail(crash) == [
        "--- FAIL: FuzzLoad (0.02s)",
        "    --- FAIL: FuzzLoad (0.00s)",
        "        load_test.go:7: range forms disagree",
        "    Failing input written to testdata/fuzz/FuzzLoad/beefcafe",
        "    Failing input written to testdata/fuzz/FuzzLoad/feedface",
        "FAIL",
    ]
    assert "failing target(s)" not in search_case.result.stderr
    assert "0 input(s) kept, 2 crash(es);" in search_case.result.stdout


def test_a_crash_in_the_first_of_two_targets_keeps_the_run_red(
    search_case: SearchCase,
) -> None:
    """A later clean target does not clear an earlier one's crash."""
    search_case.rust_two()
    search_case.env |= {"STUB_CRASH": "crash-abc", "STUB_CRASH_ONLY": "parse_marker"}
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    assert search_case.staged() == ["fuzz/corpus/parse_marker/crash-abc"]
    assert "clean under ASan" not in result.stdout


def test_a_go_crash_in_the_first_of_two_targets_keeps_the_run_red(
    search_case: SearchCase,
) -> None:
    """Two targets searched in turn; the first one's failing input stands."""
    search_case.go()
    search_case.env |= {"STUB_GO_TARGETS": "FuzzLoad FuzzOther"}
    clean = search_case.run_task("audit:go-fuzz")
    assert clean.returncode == 0, clean.stderr
    assert (
        "audit:go-fuzz: 2 target(s) ran 150s plain and 150s raced, clean\n"
        in clean.stdout
    )
    assert "- `FuzzOther` in example.com/x/internal/policy" in clean.stdout
    search_case.env["STUB_GO_CRASH"] = "feedface"
    crashed = search_case.run_task("audit:go-fuzz")
    assert crashed.returncode == 1, crashed.stdout
    assert [f"{SEEDS}/crash-feedface"] == search_case.staged()
    assert ", clean" not in crashed.stdout


def test_a_crash_in_the_race_pass_quotes_the_race_pass(
    search_case: SearchCase,
) -> None:
    """The finding quotes the log of the pass that wrote the input."""
    search_case.go()
    search_case.env |= {"STUB_GO_CRASH": "feedface", "STUB_GO_CRASH_PASS": "-race"}
    found = search_case.crashes("audit:go-fuzz")
    assert search_case.result.returncode == 1, search_case.result.stdout
    assert [subject(r) for r in found] == [f"{SEEDS}/crash-feedface"]
    assert detail(found[0])[0] == "--- FAIL: FuzzLoad (0.02s)"


@pytest.mark.parametrize(
    ("task", "says"),
    [
        ("audit:fuzz", "(no 'panicked at' or 'ERROR: ' line)"),
        ("audit:go-fuzz", "(no '--- FAIL: ' line)"),
    ],
)
def test_a_crash_whose_log_says_nothing_says_so(
    search_case: SearchCase, task: str, says: str
) -> None:
    """A crash with no line saying what crashed names the line it lacks."""
    if task == "audit:fuzz":
        search_case.rust()
        search_case.env |= {"STUB_CRASH": "crash-abc", "STUB_QUIET_CRASH": "1"}
    else:
        search_case.go()
        search_case.env |= {"STUB_GO_CRASH": "feedface", "STUB_GO_QUIET_CRASH": "1"}
    found = search_case.crashes(task)
    assert len(found) == 1, search_case.result.stderr
    assert [f"the run's log holds no line saying what crashed {says}"] == detail(
        found[0]
    )


def test_a_root_package_target_is_searched_as_itself(search_case: SearchCase) -> None:
    """A package at the module's root keeps its seeds in testdata/ there."""
    search_case.write("go.mod", "module example.com/x\n")
    search_case.write("load_test.go", GO_TEST)
    search_case.env |= {"STUB_GO_PKG": ".", "STUB_GO_IMPORT": "example.com/x"}
    search_case.find("bbb-raise", "raise\n")
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 0, result.stderr
    assert search_case.staged() == ["testdata/fuzz/FuzzLoad/bbb-raise"]
    assert "- `FuzzLoad` in example.com/x (fuzz-load): corpus" in result.stdout


def test_a_tree_git_cannot_list_for_the_copy_is_named(
    search_case: SearchCase,
) -> None:
    """Git gone before the target is copied: git's words end the run (#2013)."""
    search_case.go()
    search_case.env["STUB_BREAK_GIT"] = "list -f"
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    assert result.stderr.startswith(GIT_GONE), result.stderr
    assert result.stderr.count("\n") == 1, result.stderr
    assert not any(c.startswith("test -fuzz") for c in search_case.log("go"))


@pytest.mark.parametrize(
    ("task", "says"),
    [
        (
            "audit:fuzz",
            [
                f"audit:fuzz: parse_marker for 300s under AddressSanitizer ({NIGHTLY})",
            ],
        ),
        (
            "audit:go-fuzz",
            [
                (
                    "audit:go-fuzz: FuzzLoad in example.com/x/internal/policy"
                    " for 150s, plain"
                ),
                (
                    "audit:go-fuzz: FuzzLoad in example.com/x/internal/policy"
                    " for 150s, race detector on"
                ),
            ],
        ),
    ],
)
def test_each_search_is_announced_before_it_runs(
    search_case: SearchCase, piped: Callable[[], io.BytesIO], task: str, says: list[str]
) -> None:
    """On a pipe, as CI's log is, a search's line is out before it starts."""
    if task == "audit:fuzz":
        search_case.rust()
    else:
        search_case.go()
    teed = fuzz_search.teed
    announced: list[str] = []
    pipe = piped()

    def search(
        argv: list[str],
        log: Path,
        *,
        cwd: str = ".",
        env: dict[str, str] | None = None,
        stamped: bool = False,
    ) -> int:
        announced.append(pipe.getvalue().decode().splitlines()[-1])
        return teed(argv, log, cwd=cwd, env=env, stamped=stamped)

    search_case.monkeypatch.setattr(fuzz_search, "teed", search)
    assert search_case.run_task(task).returncode == 0
    assert says == announced


class QuietSteps(SearchCase):
    """The merge and the measurement print only when they fail (#2120)."""

    def quiet(self, task: str, variable: str, prefix: str) -> None:
        """Assert a step printing 1,000 lines and succeeding adds none."""
        self.env[variable] = "1000"
        result = self.run_task(task)
        assert result.returncode == 0, result.stderr
        assert prefix not in result.stdout + result.stderr

    def loud(self, task: str, variable: str, failing: str, prefix: str) -> str:
        """Assert a step printing 1,000 lines and failing adds its last 40.

        Returns:
            The run's standard error.

        """
        self.env[variable] = "1000"
        self.env[failing] = "1"
        result = self.run_task(task)
        assert result.returncode == 1, result.stdout
        out = result.stdout + result.stderr
        shown = [line for line in out.splitlines() if line.startswith(prefix)]
        assert [f"{prefix}{i}" for i in range(961, 1001)] == shown
        return result.stderr


@pytest.fixture
def quiet_steps(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> QuietSteps:
    """Give each row its own QuietSteps.

    Returns:
        The row's QuietSteps.

    """
    return QuietSteps(
        tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd, store=store
    )


def test_a_rust_merge_that_succeeds_prints_nothing(quiet_steps: QuietSteps) -> None:
    """LibFuzzer's merge output stays in its file."""
    quiet_steps.rust()
    quiet_steps.quiet("audit:fuzz", "STUB_MERGE_LINES", "merge line ")


def test_a_rust_merge_that_fails_prints_its_last_40_lines(
    quiet_steps: QuietSteps,
) -> None:
    """Its tail, then the finding naming the failure."""
    quiet_steps.rust()
    err = quiet_steps.loud(
        "audit:fuzz", "STUB_MERGE_LINES", "STUB_MERGE_FAIL", "merge line "
    )
    named = "audit:fuzz: parse_marker: libFuzzer's merge of the finds failed (above)"
    assert named in err
    assert err.index("merge line 1000") < err.index(named)
    assert "audit:fuzz: failing target(s): parse_marker(merge)" in err


def test_a_rust_measurement_that_succeeds_prints_nothing(
    quiet_steps: QuietSteps,
) -> None:
    """Cargo fuzz coverage's output stays in its file."""
    quiet_steps.rust()
    quiet_steps.quiet("audit:fuzz", "STUB_MEASURE_LINES", "replay line ")


def test_a_rust_measurement_that_fails_prints_its_last_40_lines(
    quiet_steps: QuietSteps,
) -> None:
    """Its tail, then the finding naming the failure."""
    quiet_steps.rust()
    err = quiet_steps.loud(
        "audit:fuzz", "STUB_MEASURE_LINES", "STUB_MEASURE_FAIL", "replay line "
    )
    named = (
        "audit:fuzz: fuzz-parse-marker: cargo fuzz coverage failed replaying the"
        " committed corpus (above)"
    )
    assert err.index("replay line 1000") < err.index(named)
    assert "audit:fuzz: failing target(s): parse_marker(measure)" in err


def test_a_rust_measurement_a_tool_ends_is_named(search_case: SearchCase) -> None:
    """A tool that fails for its output: its own words, and the target named."""
    search_case.rust()
    search_case.env["STUB_EXPORT_FAIL"] = "1"
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    assert result.stderr == (
        "fuzz-parse-marker: 0 candidate(s)\n"
        "error: planted\n"
        "audit:fuzz: failing target(s): parse_marker(measure)\n"
        "  each failed with no crash staged; the output above says why\n"
    )


def test_a_go_measurement_that_succeeds_prints_nothing(quiet_steps: QuietSteps) -> None:
    """Go test -coverprofile's output stays in its file."""
    quiet_steps.go()
    quiet_steps.quiet("audit:go-fuzz", "STUB_MEASURE_LINES", "replay line ")


def test_a_go_measurement_that_fails_prints_its_last_40_lines(
    quiet_steps: QuietSteps,
) -> None:
    """Its tail, then the finding naming the failure."""
    quiet_steps.go()
    err = quiet_steps.loud(
        "audit:go-fuzz", "STUB_MEASURE_LINES", "STUB_MEASURE_FAIL", "replay line "
    )
    named = (
        "audit:go-fuzz: fuzz-internal-policy-load: FuzzLoad's seed corpus failed"
        " under measurement (above)"
    )
    assert err.index("replay line 1000") < err.index(named)
    assert (
        "audit:go-fuzz: failing target(s):"
        " example.com/x/internal/policy.FuzzLoad(measure)"
    ) in err


def test_at_most_40_lines_are_quoted() -> None:
    """A panic with no SUMMARY in reach is cut at 40 lines."""
    log = "1 #2 NEW\n2 thread 'x' panicked at a.rs:1:1:\n"
    log += "".join(f"3 frame {i}\n" for i in range(100))
    quoted = fuzz_search.failure_lines_rust(log)
    assert len(quoted) == 40
    assert quoted[0] == "thread 'x' panicked at a.rs:1:1:"
    assert quoted[-1] == "frame 38"
    go = "--- FAIL: FuzzX\n" + "".join(f"    frame {i}\n" for i in range(100))
    quoted = fuzz_search.failure_lines_go(go)
    assert len(quoted) == 40
    assert quoted[-1] == "    frame 38"


def test_a_rust_log_is_quoted_from_its_error_line() -> None:
    """An `ERROR: ` line opens the quote as a panic does, unstamped once."""
    log = "1 #2 NEW\n2 ==7== ERROR: AddressSanitizer: 3 x\n3 SUMMARY: done\n4 after\n"
    assert fuzz_search.failure_lines_rust(log) == [
        "==7== ERROR: AddressSanitizer: 3 x",
        "SUMMARY: done",
    ]


def test_a_log_with_no_crash_line_quotes_nothing() -> None:
    """No `panicked at`, `ERROR: ` or `--- FAIL: `: nothing."""
    assert fuzz_search.failure_lines_rust("1 #2 NEW cov: 1\n2 Done\n") == []
    assert (
        fuzz_search.failure_lines_go("fuzz: elapsed: 3s\nok\n    --- FAIL: x\n") == []
    )


@pytest.mark.parametrize(
    ("lacking", "says"),
    [
        (fuzz_search_rust.LACKING, "(no 'panicked at' or 'ERROR: ' line)"),
        (fuzz_search_go.LACKING, "(no '--- FAIL: ' line)"),
    ],
)
def test_a_crash_with_no_crash_line_says_so(
    lacking: str,
    says: str,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The finding's detail names what the log lacked."""
    as_task("audit:fuzz")
    fuzz_search.crash([], lacking, "s", "m")
    assert capfd.readouterr().err == (
        f"audit:fuzz: s: m\n  the run's log holds no line saying what crashed {says}\n"
    )


def test_a_nested_target_runs_and_is_measured_in_its_module(
    search_case: SearchCase,
) -> None:
    """tools/ is its own module: every go call for its target runs there.

    The listing runs in the repository's, the search in the copy's.
    """
    search_case.write("tools/go.mod", "module example.com/x/tools\n")
    search_case.write("tools/gen/gen_test.go", GO_TEST.replace("policy", "gen"))
    search_case.write("tools/gen/testdata/fuzz/FuzzLoad/seed", "go test fuzz v1\n")
    search_case.env |= {
        "STUB_GO_PKG": "gen",
        "STUB_GO_IMPORT": "example.com/x/tools/gen",
    }
    search_case.find("bbb-raise", "raise\n")
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 0, result.stderr
    assert search_case.staged() == ["tools/gen/testdata/fuzz/FuzzLoad/bbb-raise"]
    assert (
        "- `FuzzLoad` in example.com/x/tools/gen (fuzz-tools-gen-load):"
        " corpus 10.0% to 11.0%, 1 input(s) kept"
    ) in result.stdout
    calls = search_case.log("go-dir")
    module = f"{search_case.tree}/tools"
    for verb, listing in (
        ("list ./...", True),
        ("test -list", True),
        ("list -f", True),
        ("test -fuzz", False),
        ("test -race", False),
        ("test -count=1", False),
        ("list -deps", False),
        ("tool cover", False),
    ):
        ran = [c for c in calls if c.split(" ", 1)[1].startswith(verb)]
        assert ran, calls
        for call in ran:
            where = call.split(" ", 1)[0]
            assert where.endswith("/tools"), call
            assert (where == module) is listing, call
    measured = next(c for c in calls if " test -count=1 " in c)
    assert measured.endswith(" ./gen"), measured


def test_a_nested_crash_says_where_to_replay_it(search_case: SearchCase) -> None:
    """A failing input in a nested module names the module to replay it from."""
    search_case.write("tools/go.mod", "module example.com/x/tools\n")
    search_case.write("tools/gen/gen_test.go", GO_TEST.replace("policy", "gen"))
    search_case.env |= {
        "STUB_GO_PKG": "gen",
        "STUB_GO_IMPORT": "example.com/x/tools/gen",
        "STUB_GO_CRASH": "feedface",
    }
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    assert (
        "with: go test -run=FuzzLoad/crash-feedface example.com/x/tools/gen"
        " (from tools)\n"
    ) in result.stderr


def test_a_root_package_target_is_named_by_its_function() -> None:
    """At the root the leg is the target's name alone; elsewhere its directory's."""
    assert fuzz_search_go.Target(".", "example.com/x", "FuzzLoad", ".").leg == (
        "fuzz-load"
    )
    root = fuzz_search_go.Target(".", "example.com/x", "FuzzLoad", ".")
    assert root.seeds == "testdata/fuzz/FuzzLoad"
    deep = fuzz_search_go.Target(
        "tools", "example.com/x/tools/gen", "FuzzA", "tools/gen"
    )
    assert (deep.leg, deep.seeds) == (
        "fuzz-tools-gen-a",
        "tools/gen/testdata/fuzz/FuzzA",
    )


def test_fuzz_target_set_runs_that_target_alone(search_case: SearchCase) -> None:
    """Of two targets, FUZZ_TARGET's is the only one searched."""
    search_case.rust_two()
    search_case.env["FUZZ_TARGET"] = "parse_date"
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 0, result.stderr
    assert search_case.searched() == ["parse_date"]
    assert "- `parse_date` (fuzz-parse-date):" in result.stdout
    assert "- `parse_marker`" not in result.stdout


def test_fuzz_target_unset_runs_every_target(search_case: SearchCase) -> None:
    """With no FUZZ_TARGET, a local run searches every target in turn."""
    search_case.rust_two()
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 0, result.stderr
    assert search_case.searched() == ["parse_marker", "parse_date"]


def test_an_unknown_rust_target_is_red_naming_it(search_case: SearchCase) -> None:
    """A name cargo fuzz list does not print is red, and nothing is searched."""
    search_case.rust_two()
    search_case.env["FUZZ_TARGET"] = "parse_time"
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    assert result.stderr == (
        "audit:fuzz: FUZZ_TARGET 'parse_time' is no fuzz target of"
        " fuzz/Cargo.toml (cargo fuzz list: parse_marker parse_date)\n"
        "  repo-deep-tests.yml's matrix lists the targets audit_legs.py reads"
        " from the tree;\n"
        "  a local run names one of the targets, or leaves FUZZ_TARGET unset"
        " to run every one\n"
    )
    assert search_case.searched() == []


def test_a_rust_target_with_no_fuzz_crate_is_red_naming_it(
    search_case: SearchCase,
) -> None:
    """A named target on a tree with no fuzz/ is red, not skipped."""
    search_case.write("Cargo.toml", "[workspace]\n")
    search_case.env["FUZZ_TARGET"] = "parse_marker"
    said = (
        "audit:fuzz: FUZZ_TARGET 'parse_marker' is no fuzz target of this"
        " tree (no fuzz/)"
    )
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    assert said in result.stderr


@pytest.mark.parametrize(
    ("task", "says"),
    [
        ("audit:fuzz", "audit:fuzz: no fuzz/, skipped\n"),
        ("audit:go-fuzz", "audit:go-fuzz: no go.mod tracked, skipped\n"),
    ],
)
def test_a_tree_with_nothing_to_fuzz_is_skipped(
    search_case: SearchCase, task: str, says: str
) -> None:
    """No fuzz/, no go.mod, no FUZZ_TARGET: the task's skip line, green, no tool run."""
    search_case.write("README.md", "x\n")
    ran = search_case.run_task(task)
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, says, "")
    assert search_case.log("cargo") + search_case.log("go") == []


def test_a_go_tree_with_no_fuzz_target_is_skipped(
    search_case: SearchCase, flushed: Callable[[], support.Flushed]
) -> None:
    """A module whose packages hold no Fuzz test is skipped, green.

    Nothing ran and nothing failed `go list`, so the skip stands (#2279).
    """
    search_case.write("go.mod", "module example.com/x\n")
    search_case.env |= {"STUB_GO_FAIL": "test -list", "STUB_GO_FAIL_OUT": "FuzzLoad"}
    said = flushed()
    result = search_case.run_task("audit:go-fuzz")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert (
        said.at == [said.getvalue()] == ["audit:go-fuzz: no Go fuzz targets, skipped\n"]
    )


def test_a_go_target_with_no_go_mod_is_red_naming_it(search_case: SearchCase) -> None:
    """A named Go target on a tree with no go.mod is red, not skipped."""
    search_case.env["FUZZ_TARGET"] = "FuzzLoad"
    said = (
        "audit:go-fuzz: FUZZ_TARGET 'FuzzLoad' is no fuzz target of this tree"
        " (no go.mod tracked)\n"
    )
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    assert said in result.stderr


def test_a_go_target_is_picked_by_name_and_package(search_case: SearchCase) -> None:
    """FUZZ_TARGET and FUZZ_PACKAGE name the package directory's target."""
    search_case.go()
    search_case.env |= {
        "FUZZ_TARGET": "FuzzLoad",
        "FUZZ_PACKAGE": "internal/policy",
        "STUB_GO_TARGETS": "FuzzAlpha FuzzLoad",
    }
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 0, result.stderr
    assert "- `FuzzLoad` in example.com/x/internal/policy" in result.stdout
    assert "FuzzAlpha" not in result.stdout


def test_an_unknown_go_target_is_red_naming_it(search_case: SearchCase) -> None:
    """A Go target in a package that does not hold it is red, naming both."""
    search_case.go()
    search_case.env |= {"FUZZ_TARGET": "FuzzLoad", "FUZZ_PACKAGE": "cmd/x"}
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    assert (
        "audit:go-fuzz: FUZZ_TARGET 'FuzzLoad' in 'cmd/x' is no fuzz target"
        " of this tree's Go packages"
    ) in result.stderr
    assert not any(c.startswith("test -fuzz") for c in search_case.log("go"))


def test_another_go_target_name_is_not_searched(search_case: SearchCase) -> None:
    """FUZZ_TARGET names a function the package does not hold: red."""
    search_case.go()
    search_case.env["FUZZ_TARGET"] = "FuzzOther"
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    assert "FUZZ_TARGET 'FuzzOther' is no fuzz target" in result.stderr


@pytest.mark.parametrize(
    ("failing", "step"),
    [
        ("test -race", "race"),
        ("list -deps", "measure"),
    ],
)
def test_a_go_step_that_fails_is_named(
    search_case: SearchCase, failing: str, step: str
) -> None:
    """Each step's failure is named in the closing finding, by its step."""
    search_case.go()
    search_case.env["STUB_GO_FAIL"] = failing
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    assert result.stderr.endswith(
        "audit:go-fuzz: failing target(s):"
        f" example.com/x/internal/policy.FuzzLoad({step})\n"
        "  each failed with no input staged; the output above says why\n"
    )


def test_a_package_go_cannot_place_is_not_searched(search_case: SearchCase) -> None:
    """`go list -f {{.Dir}}` failing: the target is not run, and is red (#2279).

    With no other target run, the run is judged, not skipped: the
    closing finding names the target go could not place.
    """
    search_case.go()
    search_case.env |= {"STUB_GO_FAIL": "list -f", "STUB_GO_TARGETS": "FuzzA FuzzLoad"}
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    assert "no Go fuzz targets, skipped" not in result.stdout
    assert (
        "audit:go-fuzz: failing target(s):"
        " example.com/x/internal/policy.FuzzA(list)"
        " example.com/x/internal/policy.FuzzLoad(list)\n"
    ) in result.stderr
    assert not any(c.startswith("test -fuzz") for c in search_case.log("go"))


def test_a_package_outside_its_module_is_not_searched(search_case: SearchCase) -> None:
    """It cannot be measured in its module: each named, never run (#3664)."""
    search_case.go()
    search_case.env |= {
        "STUB_GO_DIR": f"{search_case.tree}-2/internal/policy",
        "STUB_GO_TARGETS": "FuzzA FuzzLoad",
    }
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    assert (
        "audit:go-fuzz: failing target(s):"
        " example.com/x/internal/policy.FuzzA(list)"
        " example.com/x/internal/policy.FuzzLoad(list)\n"
    ) in result.stderr
    assert not any(c.startswith("test -fuzz") for c in search_case.log("go"))


def test_a_duration_go_never_prints_names_the_target(search_case: SearchCase) -> None:
    """A target can print one: its measurement is red, and the run ends (#3664)."""
    search_case.go()
    search_case.env["STUB_GO_ELAPSED"] = "1.2.3s"
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    assert result.stderr.endswith(
        "audit:go-fuzz: could not read the Go duration '1.2.3s'\n"
        "audit:go-fuzz: failing target(s):"
        " example.com/x/internal/policy.FuzzLoad(measure)\n"
        "  each failed with no input staged; the output above says why\n"
    )


def test_two_targets_of_one_leg_are_each_searched(search_case: SearchCase) -> None:
    """A local run hands on no artifact, so each has a scratch of its own (#3664)."""
    search_case.go()
    search_case.env["STUB_GO_TARGETS"] = "Fuzz\u00c9 Fuzz\u00c8"
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 0, result.stderr
    assert "audit:go-fuzz: 2 target(s) ran 150s plain and 150s raced" in result.stdout


def test_a_go_proposal_git_cannot_read_is_named(search_case: SearchCase) -> None:
    """A proposal whose tree is gone: git's one finding ends the run (#3063)."""
    search_case.go()
    search_case.propose({f"{SEEDS}/a": "raise\n"})
    named = "refs/remotes/origin/fuzz-corpus^{tree}"
    tree = search_case.git("rev-parse", named).strip()
    (search_case.tree / ".git/objects" / tree[:2] / tree[2:]).unlink()
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 1, result.stdout
    assert result.stderr.startswith(
        f"audit:go-fuzz: git could not list {SEEDS}/ on origin/fuzz-corpus (exit 128): "
    ), result.stderr
    assert result.stderr.count("\n") == 1, result.stderr
    assert not any(c.startswith("test -fuzz") for c in search_case.log("go"))


def test_go_missing_is_red_naming_the_pin(search_case: SearchCase) -> None:
    """A go.mod with no go named is red, naming it."""
    search_case.go()
    search_case.env["PATH"] = support.git_only(search_case.tmp / "empty")
    result = search_case.run_task("audit:go-fuzz")
    assert (result.returncode, result.stderr) == (
        1,
        f"audit:go-fuzz: {standins.unasked('go')}\n",
    )


def test_cargo_fuzz_missing_is_red_naming_its_environment(
    search_case: SearchCase,
) -> None:
    """A fuzz/ with no cargo-fuzz on PATH is red, naming its environment."""
    search_case.rust()
    (search_case.stubs / "cargo-fuzz").unlink()
    search_case.env["PATH"] = search_case.bare_path()
    result = search_case.run_task("audit:fuzz")
    assert (result.returncode, result.stderr) == (
        1,
        (
            "audit:fuzz: cargo-fuzz missing — the belt pins it lazy;"
            " install it by name:\n"
            "    MISE_ENV=rust,fuzz mise install cargo:cargo-fuzz\n"
            f"  {support.lacks('fuzz')}\n"
        ),
    )


def test_an_undeclared_nightly_is_red_with_its_remedy(search_case: SearchCase) -> None:
    """No FUZZ_TOOLCHAIN: red, with the mise.toml it needs."""
    search_case.rust()
    del search_case.env["FUZZ_TOOLCHAIN"]
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    assert result.stderr == (
        "audit:fuzz: FUZZ_TOOLCHAIN is not declared — sanitized fuzzing needs a"
        " nightly toolchain\n"
        "  AddressSanitizer is cargo-fuzz's default and needs -Zsanitizer, so"
        " stable cannot run it\n"
        "  declare BOTH toolchains in this repo's mise.rust.toml (mise holds and locks"
        " both):\n"
        "    [tools]\n"
        "    rust = [\n"
        '      { version = "1.xx.x", profile = "minimal",'
        ' components = "clippy,rustfmt,llvm-tools" },\n'
        '      { version = "nightly-YYYY-MM-DD", profile = "minimal",'
        ' components = "rust-src,llvm-tools" },\n'
        "    ]\n"
        "    [env]\n"
        '    FUZZ_TOOLCHAIN = "nightly-YYYY-MM-DD"\n'
        "  a dated nightly, never bare 'nightly' — a moving channel is not a"
        " pinned input\n"
    )
    assert search_case.log("cargo") == []


def test_a_nightly_not_installed_is_red(search_case: SearchCase) -> None:
    """A declared nightly rustup does not list is red, naming it."""
    search_case.rust()
    search_case.env["STUB_NO_NIGHTLY"] = "1"
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    assert result.stderr == (
        f"audit:fuzz: FUZZ_TOOLCHAIN='{NIGHTLY}' is declared but not installed\n"
        "  it rides the rust pin in mise.rust.toml so it installs before tasks run,"
        " never mid-run\n"
    )


def test_a_listing_rustup_fails_after_says_nothing() -> None:
    """The nightly and rust-src are both printed, and neither is believed."""
    listed = Answer(1, f"{NIGHTLY}\nrust-src\n".encode())
    with (
        answering(lambda _: listed, FUZZ_TOOLCHAIN=NIGHTLY),
        pytest.raises(findings.RefusedError, match=r" is declared but not installed$"),
    ):
        fuzz_search_rust.nightly()


def test_a_nightly_without_rust_src_is_red(search_case: SearchCase) -> None:
    """--careful needs rust-src: red, with the pin that declares it."""
    search_case.rust()
    search_case.env["STUB_NO_SRC"] = "1"
    result = search_case.run_task("audit:fuzz")
    assert result.returncode == 1, result.stdout
    assert result.stderr == (
        "audit:fuzz: the nightly lacks rust-src, which --careful needs (it"
        " implies -Zbuild-std)\n"
        "  components ride the pin, so declare them there rather than adding"
        " them by hand:\n"
        "    rust = [\n"
        '      { version = "1.xx.x", profile = "minimal",'
        ' components = "clippy,rustfmt,llvm-tools" },\n'
        f'      {{ version = "{NIGHTLY}", profile = "minimal",'
        ' components = "rust-src,llvm-tools" },\n'
        "    ]\n"
    )


def test_a_failing_target_listing_is_red(search_case: SearchCase) -> None:
    """`cargo fuzz list` failing is red, and nothing is searched."""
    search_case.rust()
    search_case.env["STUB_LIST_FAIL"] = "1"
    result = search_case.run_task("audit:fuzz")
    assert (result.returncode, result.stderr) == (
        1,
        "audit:fuzz: cargo fuzz list failed (above)\n",
    )
    assert search_case.searched() == []


def test_the_go_task_passes_half_the_budget_to_each_pass(
    search_case: SearchCase,
) -> None:
    """FUZZ_SECONDS 300: the plain and the race pass are 150s each."""
    search_case.go()
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 0, result.stderr
    passes = [c for c in search_case.log("go") if " -fuzz " in f" {c} "]
    assert len(passes) == 2, passes
    for call in passes:
        assert "-fuzztime 150s" in call
    assert passes[1].startswith("test -race"), passes
    # The race detector needs cgo; the plain pass keeps the tree's own.
    enabled = [c.split(" ", 1)[0] for c in search_case.log("go-env") if " -fuzz " in c]
    assert enabled == ["unset", "1"]
    assert (
        "audit:go-fuzz: FuzzLoad in example.com/x/internal/policy for 150s, plain\n"
        in result.stdout
    )
    assert (
        "audit:go-fuzz: FuzzLoad in example.com/x/internal/policy for 150s, race"
        " detector on\n"
    ) in result.stdout
    assert (
        "plain: last new coverage at 3s of 150s; race: last new coverage at 3s of 150s"
        in result.stdout
    )


def test_each_pass_bounds_shrinking_by_a_count(search_case: SearchCase) -> None:
    """Go's default is 60s an input, which starves a large-seed target (#3378)."""
    search_case.go()
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 0, result.stderr
    passes = [
        words for c in search_case.log("go") if "-fuzz" in (words := c.split(" "))
    ]
    assert ["-race" in words for words in passes] == [False, True]
    for words in passes:
        assert words[words.index("-fuzzminimizetime") + 1] == "100x"


@pytest.mark.parametrize("named", [{}, {"FUZZ_SECONDS": ""}], ids=["unset", "empty"])
def test_a_search_with_no_budget_named_runs_five_hours(
    search_case: SearchCase, named: dict[str, str]
) -> None:
    """18000s for a Rust target, 9000s a pass for Go (#3807).

    The deep tests hand an Actions variable nobody set as an empty string.
    """
    del search_case.env["FUZZ_SECONDS"]
    search_case.env |= named
    search_case.rust()
    search_case.go()
    rust = search_case.run_task("audit:fuzz")
    assert rust.returncode == 0, rust.stderr
    search = next(
        line for line in search_case.log("cargo") if "-max_total_time" in line
    )
    assert search.endswith("-- -max_total_time=18000 -timeout=9"), search
    assert (
        f"audit:fuzz: parse_marker for 18000s under AddressSanitizer ({NIGHTLY})"
        in rust.stdout
    )
    go = search_case.run_task("audit:go-fuzz")
    assert go.returncode == 0, go.stderr
    passes = [c for c in search_case.log("go") if " -fuzz " in f" {c} "]
    assert passes
    for call in passes:
        assert "-fuzztime 9000s" in call


@pytest.mark.parametrize(
    ("task", "seconds", "passes"),
    [
        ("audit:fuzz", "abc", 1),
        ("audit:fuzz", "0", 1),
        ("audit:fuzz", "-5", 1),
        ("audit:go-fuzz", "0", 2),
        ("audit:go-fuzz", "1", 2),
        ("audit:go-fuzz", "1.5", 2),
    ],
)
def test_a_budget_with_no_second_for_a_pass_is_refused(
    search_case: SearchCase, task: str, seconds: str, passes: int
) -> None:
    """0 is no limit to either engine, so the search would not end (#3664)."""
    search_case.rust()
    search_case.go()
    search_case.env["FUZZ_SECONDS"] = seconds
    result = search_case.run_task(task)
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr == (
        f"{task}: FUZZ_SECONDS '{seconds}' is no whole number of seconds that gives"
        f" each of {passes} pass(es) at least one\n"
    )
    assert not search_case.searched()


def test_the_least_budget_is_a_second_a_pass(search_case: SearchCase) -> None:
    """2 seconds is one for each of Go's passes."""
    search_case.go()
    search_case.env["FUZZ_SECONDS"] = "2"
    result = search_case.run_task("audit:go-fuzz")
    assert result.returncode == 0, result.stderr
    passes = [c for c in search_case.log("go") if "-fuzztime" in c]
    assert ["-fuzztime 1s" in c for c in passes] == [True, True]


class Measure(SearchCase):
    """One measurement called alone, each failure a row (#1896)."""

    def rust_figure(self) -> tuple[str | None, str]:
        """Measure parse_marker's tracked corpus.

        Returns:
            The figure and stderr.

        """
        corpus = self.tree / "fuzz/corpus/parse_marker"
        return self.measured(
            "audit:fuzz",
            lambda log: fuzz_measure.rust("fuzz-x", "parse_marker", corpus, log),
        )

    def go_figure(
        self, module: str = ".", package: str = "internal/policy"
    ) -> tuple[str | None, str]:
        """Measure FuzzLoad's seeds in `package`, inside `module`.

        Returns:
            The figure and stderr.

        """
        return self.measured(
            "audit:go-fuzz",
            lambda log: fuzz_measure.go("fuzz-x", module, package, "FuzzLoad", log),
        )


@pytest.fixture
def measure(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Measure:
    """Give each row its own Measure.

    Returns:
        The row's Measure.

    """
    return Measure(tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd, store=store)


def test_a_rust_figure_is_the_share_of_tracked_lines(measure: Measure) -> None:
    """10 of 100 lines: `10`, over the tracked sources outside the harnesses."""
    measure.rust()
    assert measure.rust_figure() == ("10", "")
    export = next(c for c in measure.log("cargo") if c.startswith("fuzz coverage"))
    assert export.endswith(f"parse_marker {measure.tree}/fuzz/corpus/parse_marker")


def test_a_rust_target_with_no_corpus_is_refused(measure: Measure) -> None:
    """An empty corpus would decide nothing: refused, nothing run."""
    measure.rust()
    (measure.tree / "fuzz/corpus/parse_marker/seed").unlink()
    figure, err = measure.rust_figure()
    assert figure is None
    assert err == (
        "audit:fuzz: fuzz-x: fuzz target 'parse_marker' has no committed corpus — a\n"
        f"{READS_NOTHING} (lint:fuzz-build names the remedy)\n"
    )
    assert measure.log("cargo") == []


def test_a_rust_measurement_with_no_rustc_is_refused(measure: Measure) -> None:
    """No rustc pinned: the compiler's directory cannot be named."""
    measure.rust()
    (measure.stubs / "rustc").unlink()
    measure.env["PATH"] = measure.bare_path()
    figure, err = measure.rust_figure()
    assert figure is None
    assert err == standins.refused("audit:fuzz", "rustc")


def test_a_rust_sysroot_that_cannot_be_read_is_refused(measure: Measure) -> None:
    """`rustc --print sysroot` failing ends the measurement."""
    measure.rust()
    measure.env["STUB_SYSROOT_FAIL"] = "1"
    assert measure.rust_figure() == (None, "")
    assert measure.log("cargo") == []


def test_a_toolchain_with_no_llvm_cov_is_refused(measure: Measure) -> None:
    """llvm-tools declared but its binary absent: red, naming the path."""
    measure.rust()
    (measure.tools / "llvm-cov").unlink()
    figure, err = measure.rust_figure()
    assert figure is None
    assert err == (
        f"audit:fuzz: no llvm-cov at {measure.tools / 'llvm-cov'} — the llvm-tools"
        " component is declared but\n"
        "  its binaries are not where the toolchain keeps them\n"
    )


@pytest.mark.parametrize(
    ("metadata", "says"),
    [
        (
            "fail",
            (
                f"audit:fuzz: {support.METADATA} --manifest-path fuzz/Cargo.toml"
                " exited 1\n"
            ),
        ),
        (
            "none",
            "audit:fuzz: cargo metadata's target_directory for fuzz/ is not a string\n",
        ),
        (
            "empty",
            (
                "audit:fuzz: cargo metadata named no target_directory for fuzz/ —"
                " nowhere to build into\n"
            ),
        ),
    ],
)
def test_a_fuzz_crate_cargo_cannot_place_is_refused(
    measure: Measure, metadata: str, says: str
) -> None:
    """No build directory, no replay."""
    measure.rust()
    measure.env["STUB_METADATA"] = metadata
    assert measure.rust_figure() == (None, says)
    assert not any(c.startswith("fuzz coverage") for c in measure.log("cargo"))


def test_an_export_that_counts_no_line_is_refused(measure: Measure) -> None:
    """A figure over no line would decide nothing: refused, naming the count."""
    measure.rust()
    measure.env["STUB_LINES"] = "0"
    figure, err = measure.rust_figure()
    assert figure is None
    assert err == (
        "audit:fuzz: fuzz-x: llvm-cov counted no tracked line (count '0') — a\n"
        f"{READS_NOTHING}\n"
    )


def test_an_export_that_is_not_json_is_refused(measure: Measure) -> None:
    """An export llvm-cov did not write as JSON: the loader's reason (#1676)."""
    measure.rust()
    measure.env["STUB_EXPORT"] = "no"
    assert measure.rust_figure() == (
        None,
        (
            "audit:fuzz: fuzz-x: llvm-cov's export could not be read:"
            " Expecting value: line 1 column 1 (char 0)\n"
        ),
    )


@pytest.mark.parametrize(
    ("export", "why"),
    [
        pytest.param("[]", "the export is not an object", id="a-list"),
        pytest.param("{}", "data is not a list", id="no-data"),
        pytest.param('{"data": []}', "data is empty", id="empty-data"),
        pytest.param('{"data": [1]}', "data[0] is not an object", id="data-0"),
        pytest.param(
            '{"data": [{}]}', "data[0].totals is not an object", id="no-totals"
        ),
        pytest.param(
            '{"data": [{"totals": {}}]}',
            "data[0].totals.lines is not an object",
            id="no-lines",
        ),
        pytest.param(
            '{"data": [{"totals": {"lines": {"count": true, "covered": 1}}}]}',
            "data[0].totals.lines.count is not an integer",
            id="a-bool-count",
        ),
    ],
)
def test_an_export_of_another_shape_is_refused_by_its_reader(
    measure: Measure, export: str, why: str
) -> None:
    """Each field the totals are read from is named when it is wrong (#1676)."""
    measure.rust()
    measure.env["STUB_EXPORT"] = export
    assert measure.rust_figure() == (
        None,
        f"audit:fuzz: fuzz-x: llvm-cov's export could not be read: {why}\n",
    )


def test_a_failed_export_passes_llvm_cov_s_words_through(measure: Measure) -> None:
    """llvm-cov fails: its own errors, and no figure read from nothing."""
    measure.rust()
    measure.env["STUB_EXPORT_FAIL"] = "1"
    assert measure.rust_figure() == (None, "error: planted\n")


def test_a_go_figure_is_the_profile_total(measure: Measure) -> None:
    """`go tool cover`'s total, as Go prints it."""
    measure.go()
    assert measure.go_figure() == ("10.0", "")


def test_a_root_package_is_measured_as_itself(measure: Measure) -> None:
    """The root's own package is `./.` from the root module."""
    measure.write("go.mod", "module example.com/x\n")
    measure.env["STUB_GO_PKG"] = "."
    assert measure.go_figure(".", ".") == ("10.0", "")
    deps = next(c for c in measure.log("go") if c.startswith("list -deps"))
    assert deps.endswith(" ./.")


def test_a_nested_module_s_package_is_measured_in_it(measure: Measure) -> None:
    """tools/ is its own module: the replay runs there, on ./internal/x."""
    measure.write("go.mod", "module example.com/x\n")
    measure.write("tools/go.mod", "module example.com/x/tools\n")
    measure.write("tools/internal/x/x_test.go", GO_TEST.replace("policy", "x"))
    measure.env["STUB_GO_PKG"] = "internal/x"
    assert measure.go_figure("tools", "tools/internal/x") == ("10.0", "")
    module = f"{measure.tree}/tools"
    calls = measure.log("go-dir")
    assert [
        f"{module} list -deps",
        f"{module} test -count=1",
        f"{module} tool cover",
    ] == [" ".join(c.split(" ")[:3]) for c in calls]
    measured = next(c for c in calls if " test -count=1 " in c)
    assert measured.endswith(" ./internal/x"), measured


@pytest.mark.parametrize(
    ("variable", "value", "says"),
    [
        ("STUB_GO_FAIL", "list -deps", "go: list -deps failed\n"),
        (
            "STUB_DEPS",
            "none",
            (
                "audit:go-fuzz: fuzz-x: go list named no package of the module"
                " for ./internal/policy\n"
            ),
        ),
        (
            "STUB_GO_FAIL",
            "tool cover",
            (
                "go: tool cover failed\naudit:go-fuzz: fuzz-x: could not read a"
                f" total from the Go profile — a\n{READS_NOTHING}\n"
            ),
        ),
        (
            "STUB_NO_TOTAL",
            "1",
            (
                "audit:go-fuzz: fuzz-x: could not read a total from the Go"
                f" profile — a\n{READS_NOTHING}\n"
            ),
        ),
        (
            "STUB_TOTAL",
            "nan%",
            (
                "audit:go-fuzz: fuzz-x: could not read a total from the Go"
                f" profile — a\n{READS_NOTHING}\n"
            ),
        ),
    ],
)
def test_a_go_measurement_that_reads_nothing_is_refused(
    measure: Measure, variable: str, value: str, says: str
) -> None:
    """Each step that answers nothing ends the measurement, saying so."""
    measure.go()
    measure.env[variable] = value
    assert measure.go_figure() == (None, says)


def test_a_total_from_a_failed_go_report_is_not_read(measure: Measure) -> None:
    """`go tool cover` prints a total and fails: refused, the total not taken."""
    measure.go()
    measure.env["STUB_GO_FAIL"] = "tool cover"
    measure.env["STUB_GO_FAIL_OUT"] = "total:\t(statements)\t50.0%"
    assert measure.go_figure() == (
        None,
        (
            "go: tool cover failed\naudit:go-fuzz: fuzz-x: could not read a"
            f" total from the Go profile — a\n{READS_NOTHING}\n"
        ),
    )


def test_a_rust_measurement_asks_each_tool_once(measure: Measure) -> None:
    """Cargo names the build directory and replays; llvm-cov reads its profile.

    The build directory is the compiler's own (#1877); the export reads
    the tracked Rust outside the harnesses, by absolute path.
    """
    measure.rust()
    assert measure.rust_figure() == ("10", "")
    build = f"{measure.tree}/target/coverage-{support.stand_in_digest()}"
    corpus = measure.tree / "fuzz/corpus/parse_marker"
    assert [
        (
            "metadata --no-deps --format-version 1 --locked"
            " --manifest-path fuzz/Cargo.toml"
        ),
        f"fuzz coverage -s none --target-dir {build} parse_marker {corpus}",
    ] == measure.log("cargo")
    assert [
        (
            "export -summary-only"
            " -instr-profile=fuzz/coverage/parse_marker/coverage.profdata"
            f" {build}/{HOST}/release/parse_marker {measure.tree}/src/lib.rs"
        )
    ] == measure.log("llvm-cov")


def test_a_target_s_stale_raw_profiles_are_cleared(measure: Measure) -> None:
    """A fuzz/coverage it did not make stays; the target's raw/ is emptied."""
    measure.rust()
    raw = measure.tree / "fuzz/coverage/parse_marker/raw"
    raw.mkdir(parents=True)
    (raw / "old.profraw").write_text("")
    assert measure.rust_figure() == ("10", "")
    assert not raw.exists()
    assert (measure.tree / "fuzz/coverage/parse_marker/coverage.profdata").is_file()


def test_a_compiler_that_names_no_host_has_no_llvm_cov(
    measure: Measure, store: standins.Store
) -> None:
    """`rustc -vV` with no host line: the path is named without one."""
    measure.rust()
    hostless = RUSTC.replace("\\nhost: x86_64-unknown-linux-gnu", "")
    store.toolchain(measure.stubs / "rustc", hostless)
    figure, err = measure.rust_figure()
    assert figure is None
    rustlib = measure.tools.parents[1]
    assert err == (
        f"audit:fuzz: no llvm-cov at {rustlib}/bin/llvm-cov — the llvm-tools"
        " component is declared but\n"
        "  its binaries are not where the toolchain keeps them\n"
    )


@pytest.mark.parametrize(
    ("lines", "says"),
    [
        pytest.param('{"count": 1, "covered": 1}', ("100", ""), id="one-line"),
        pytest.param(
            '{"count": 10000000, "covered": 1}', ("1e-05", ""), id="a-small-share"
        ),
        pytest.param(
            '{"count": 100}',
            (
                None,
                (
                    "audit:fuzz: fuzz-x: llvm-cov's export could not be read:"
                    " data[0].totals.lines.covered is not an integer\n"
                ),
            ),
            id="no-covered",
        ),
        pytest.param(
            '{"count": 1, "covered": 2}',
            (
                None,
                "audit:fuzz: fuzz-x: llvm-cov covered 2 of 1 tracked line(s)\n",
            ),
            id="more-than-there-are",
        ),
        pytest.param(
            '{"count": 1, "covered": -1}',
            (
                None,
                "audit:fuzz: fuzz-x: llvm-cov covered -1 of 1 tracked line(s)\n",
            ),
            id="fewer-than-none",
        ),
        pytest.param('{"count": 1, "covered": 0}', ("0", ""), id="none"),
    ],
)
def test_the_figure_is_read_from_the_line_totals(
    measure: Measure, lines: str, says: tuple[str | None, str]
) -> None:
    """Covered over count, as a percent in its shortest exact form."""
    measure.rust()
    measure.env["STUB_EXPORT"] = f'{{"data": [{{"totals": {{"lines": {lines}}}}}]}}'
    assert measure.rust_figure() == says


def test_metadata_that_is_no_object_is_the_reads_refusal(
    measure: Measure,
) -> None:
    """Cargo printing a JSON list: the read's finding, never a traceback (#2444)."""
    measure.rust()
    measure.env["STUB_METADATA"] = "list"
    assert measure.rust_figure() == (
        None,
        "audit:fuzz: cargo metadata is not a JSON object\n",
    )


def test_a_go_measurement_covers_the_module_s_packages(measure: Measure) -> None:
    """-coverpkg joins the module's packages Go lists, blank lines dropped."""
    measure.go()
    measure.env["STUB_DEPS_ALSO"] = "example.com/x/internal/load"
    assert measure.go_figure() == ("10.0", "")
    calls = measure.log("go")
    assert [c for c in calls if c.startswith("list ")] == [
        (
            "list -deps -f {{if and .Module .Module.Main}}{{.ImportPath}}{{end}}"
            " ./internal/policy"
        )
    ]
    measured = next(c for c in calls if c.startswith("test "))
    profile = measured.split("-coverprofile=", 1)[1].split(" ", 1)[0]
    assert [
        (
            "test -count=1 -run ^FuzzLoad$ -coverpkg=example.com/x/internal/policy,"
            f"example.com/x/internal/load -coverprofile={profile} ./internal/policy"
        ),
        f"tool cover -func={profile}",
    ] == [c for c in calls if not c.startswith("list ")]
    assert profile.endswith("/fuzz-x.out"), profile


def test_logged_keeps_a_passing_tool_s_words_in_its_log(tmp_path: Path) -> None:
    """Exit 0: stdout and stderr both in the log, under the env handed in."""
    log = tmp_path / "step.log"
    ran = fuzz_measure.logged(
        log,
        ["bash", "-c", 'echo "out $PLANTED"; echo "err $PWD" >&2'],
        cwd=str(tmp_path),
        env={"PLANTED": "given"},
    )
    assert ran
    assert log.read_text() == f"out given\nerr {tmp_path}\n"


def test_logged_prints_a_failing_tool_s_tail_as_text(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A byte that is not UTF-8 is printed replaced; the tail goes to stderr."""
    log = tmp_path / "step.log"
    script = "printf 'one\\nbad \\377 byte\\n' >&2; exit 3"
    assert not fuzz_measure.logged(log, ["bash", "-c", script])
    assert capfd.readouterr() == ("", "one\nbad \\xff byte\n")


class Select(SearchCase):
    """The rule alone, over a scratch corpus and a stand-in figure."""

    def select(
        self,
        figures: list[str | None],
        candidates: list[Path],
        corpus: str = "corpus",
    ) -> tuple[tuple[str, str, int] | None, str]:
        """Select over `candidates`, each measurement the next of `figures`.

        `corpus` is under the row's directory. A None among `figures` is
        a measurement whose tool failed, its words its own.

        Returns:
            What it returned, and its stderr.

        """
        answers = iter(figures)

        def measured() -> str:
            figure = next(answers)
            if figure is None:
                raise subprocess.CalledProcessError(1, "measure")
            return figure

        got, _out, err = self.caught(
            "audit:fuzz",
            lambda: fuzz_search.select(
                "fuzz-x",
                self.tmp / corpus,
                measured,
                lambda f: fuzz_search.stage(f, self.stage, f"fuzz/corpus/x/{f.name}"),
                candidates,
            ),
        )
        assert got is None or isinstance(got, tuple)
        return got, err

    def candidate(self, name: str) -> Path:
        """Plant a candidate.

        Returns:
            Its path.

        """
        path = self.finds / name
        path.write_text(name)
        return path


@pytest.fixture
def rule(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Select:
    """Give each row its own Select.

    Returns:
        The row's Select.

    """
    return Select(tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd, store=store)


def test_only_a_higher_figure_keeps_a_candidate(
    rule: Select,
) -> None:
    """Of c, a and b, only b raises the figure: it alone is kept."""
    files = [rule.candidate(n) for n in ("c", "a", "b")]
    got, err = rule.select(["10", "10", "12", "12", "12"], files)
    assert got == ("10", "12", 1)
    assert err == (
        "fuzz-x: 3 candidate(s)\n"
        "fuzz-x: corpus reaches 10% of the lines it links\n"
        "fuzz-x: 1 candidate(s) added: 10%\n"
        "fuzz-x: 2 candidate(s) added: 12%\n"
        "fuzz-x: 1 candidate(s) added: 12%\n"
        "fuzz-x: 1 candidate(s) added: 12%\n"
    )
    assert rule.staged() == ["fuzz/corpus/x/b"]
    # What raised it stays for the next measurement; nothing else does.
    assert [p.name for p in (rule.tmp / "corpus").iterdir()] == ["b"]


def test_a_candidate_the_corpus_holds_is_skipped(rule: Select) -> None:
    """The same name is the same input: never measured, never staged."""
    (rule.tmp / "corpus").mkdir()
    (rule.tmp / "corpus" / "a").write_text("held")
    got, err = rule.select(["10"], [rule.candidate("a")])
    assert got == ("10", "10", 0)
    assert err.startswith("fuzz-x: 0 candidate(s)\n")
    assert (rule.tmp / "corpus" / "a").read_text() == "held"


def test_a_first_measurement_that_fails_selects_nothing(rule: Select) -> None:
    """No figure for the corpus as found: None, and no figure printed."""
    assert rule.select([None], [rule.candidate("a")]) == (
        None,
        "fuzz-x: 1 candidate(s)\n",
    )


def test_a_candidate_that_cannot_be_added_is_named(rule: Select) -> None:
    """A candidate that is gone: red, naming it and the corpus."""
    gone = rule.finds / "a"
    got, err = rule.select(["10"], [gone])
    assert got is None
    assert err.endswith(f"audit:fuzz: could not add {gone} to {rule.tmp / 'corpus'}\n")


def test_a_kept_candidate_that_cannot_be_staged_ends_the_selection(
    rule: Select,
) -> None:
    """A stage that cannot be written: None, naming the file and its path."""
    (rule.stage / "fuzz").mkdir(parents=True)
    (rule.stage / "fuzz" / "corpus").write_text("a file")
    a = rule.candidate("a")
    got, err = rule.select(["10", "11"], [a])
    assert got is None
    assert err.endswith(f"audit:fuzz: could not stage {a} at fuzz/corpus/x/a\n")


def test_a_later_measurement_that_fails_ends_the_selection(rule: Select) -> None:
    """A tool that fails mid-run: what it raised, and nothing more is kept."""
    files = [rule.candidate(n) for n in ("a", "b", "c")]
    got, _err = rule.select(["10", "11", None], files)
    assert got is None
    assert rule.staged() == ["fuzz/corpus/x/a"]


def test_each_candidate_that_raises_the_figure_is_kept(rule: Select) -> None:
    """A held name is skipped, and each later one that raises it is kept."""
    (rule.tmp / "corpus").mkdir()
    (rule.tmp / "corpus" / "a").write_text("held")
    files = [rule.candidate(n) for n in ("a", "b", "c")]
    got, _err = rule.select(["10", "11", "12"], files)
    assert got == ("10", "12", 2)
    assert rule.staged() == ["fuzz/corpus/x/b", "fuzz/corpus/x/c"]


def test_a_corpus_not_yet_made_is_made(rule: Select) -> None:
    """A target with no seed yet: its corpus is made, parents and all."""
    got, _err = rule.select(["10"], [], corpus="testdata/fuzz/FuzzX")
    assert got == ("10", "10", 0)
    assert (rule.tmp / "testdata/fuzz/FuzzX").is_dir()


@dataclass
class Judged:
    """What a selection over finds that each cover some lines did."""

    result: tuple[str, str, int]
    kept: list[str]
    corpus: list[str]
    measured: int


def judged(
    tmp_path: Path, finds: list[str], figure: Callable[[int], str] = str
) -> Judged:
    """Select over `finds`, each the lines it covers, on a counting measure.

    The corpus as found is one seed covering line 0, and `figure` states
    the count of lines its files cover between them.

    Returns:
        What it returned, kept and left, and how often it measured.

    """
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "seed").write_text("0")
    candidates: list[Path] = []
    for i, lines in enumerate(finds):
        candidates.append(tmp_path / f"{i:02}")
        candidates[-1].write_text(lines)
    figures: list[str] = []
    kept: list[str] = []

    def measure() -> str:
        files = [f.read_text().split() for f in corpus.iterdir()]
        figures.append(figure(len({line for lines in files for line in lines})))
        return figures[-1]

    result = fuzz_search.select(
        "fuzz-x", corpus, measure, lambda f: kept.append(f.name), candidates
    )
    left: list[str] = sorted(f.name for f in corpus.iterdir())
    return Judged(result, kept, left, len(figures))


def test_finds_that_add_nothing_are_judged_in_groups(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """64 finds, none adding a line: seven measurements after the first (#3168).

    One at a time took 64. The count, then each measurement, is said.
    """
    got = judged(tmp_path, ["0"] * 64)
    assert got == Judged(("1", "1", 0), [], ["seed"], 1 + 7)
    assert capfd.readouterr().err.splitlines() == [
        "fuzz-x: 64 candidate(s)",
        "fuzz-x: corpus reaches 1% of the lines it links",
        *(f"fuzz-x: {n} candidate(s) added: 1%" for n in (1, 2, 4, 8, 16, 32, 1)),
    ]


@pytest.mark.parametrize("position", range(64))
def test_the_one_find_that_adds_a_line_is_kept(tmp_path: Path, position: int) -> None:
    """One find in 64 adds a line, at any position: it alone is kept (#3168)."""
    finds = ["0"] * 64
    finds[position] = "0 1"
    got = judged(tmp_path, finds)
    name = f"{position:02}"
    assert (got.result, got.kept) == (("1", "2", 1), [name])
    assert got.corpus == [name, "seed"]
    assert got.measured <= 20


def test_the_groups_start_again_after_a_kept_find(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Of eight finds the third adds a line: halved to, measured alone, kept."""
    got = judged(tmp_path, ["0", "0", "0 1", "0", "0", "0", "0", "0"])
    assert got == Judged(("1", "2", 1), ["02"], ["02", "seed"], 1 + 7)
    assert capfd.readouterr().err.splitlines() == [
        "fuzz-x: 8 candidate(s)",
        "fuzz-x: corpus reaches 1% of the lines it links",
        "fuzz-x: 1 candidate(s) added: 1%",
        "fuzz-x: 2 candidate(s) added: 2%",
        "fuzz-x: 1 candidate(s) added: 1%",
        "fuzz-x: 1 candidate(s) added: 2%",
        "fuzz-x: 1 candidate(s) added: 2%",
        "fuzz-x: 2 candidate(s) added: 2%",
        "fuzz-x: 2 candidate(s) added: 2%",
    ]


def test_finds_that_raise_a_rounded_figure_only_together_are_dropped(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Three finds of a line each cross a tenth of a percent together (#3168).

    Go's figure is rounded so. None raises it alone, so none is kept, as
    one at a time keeps none. The three before them fill the groups of
    one and two, so that these are measured in one group.
    """
    got = judged(
        tmp_path,
        ["0", "0", "0", "1", "2", "3"],
        lambda covered: f"{covered * 100 / 7000:.1f}",
    )
    assert (got.result, got.kept, got.corpus) == (("0.0", "0.0", 0), [], ["seed"])
    assert capfd.readouterr().err.splitlines()[2:] == [
        "fuzz-x: 1 candidate(s) added: 0.0%",
        "fuzz-x: 2 candidate(s) added: 0.0%",
        "fuzz-x: 3 candidate(s) added: 0.1%",
        "fuzz-x: 1 candidate(s) added: 0.0%",
        "fuzz-x: 1 candidate(s) added: 0.0%",
        "fuzz-x: 1 candidate(s) added: 0.0%",
    ]


class Proposal(SearchCase):
    """What an unmerged proposal feeds the search."""

    def proposed(
        self, dest: Path, directory: str = "fuzz/corpus/t"
    ) -> tuple[list[str] | None, str]:
        """Read `directory` on the proposal into `dest`, printing nothing.

        Returns:
            What it returned, and its stderr.

        """
        got, out, err = self.caught(
            "audit:fuzz", lambda: fuzz_search.proposed(directory, dest)
        )
        assert not out
        assert got is None or isinstance(got, list)
        return got, err

    def unanswered(self) -> str:
        """Read the proposal where git cannot, as the launcher ends it.

        Returns:
            Its one finding.

        """

        def read() -> None:
            fuzz_search.proposed("fuzz/corpus/t", self.tmp / "dest")

        status, out, err = self.call("audit:fuzz", lambda: launcher.ended(read))
        assert (status, out, err.count("\n")) == (1, "", 1), err
        return err

    def propose_tree(self, names: list[str]) -> None:
        """Commit a tree whose fuzz/corpus/t holds `names` as origin/fuzz-corpus.

        Built object by object, as git itself would refuse names such as
        `..`; each file holds its own name.
        """

        def tree(entries: list[str]) -> str:
            listing = "".join(f"{entry}\n" for entry in entries)
            return self.git_in("mktree", text=listing)

        blobs = [
            f"100644 blob {self.git_in('hash-object', '-w', '--stdin', text=n)}\t{n}"
            for n in names
        ]
        t = tree(blobs)
        corpus = tree([f"040000 tree {t}\tt"])
        fuzz = tree([f"040000 tree {corpus}\tcorpus"])
        root = tree([f"040000 tree {fuzz}\tfuzz"])
        commit = self.git_in("commit-tree", root, "-p", "HEAD", "-m", "p", text="")
        self.git("update-ref", "refs/remotes/origin/fuzz-corpus", commit)

    def git_in(self, *args: str, text: str) -> str:
        """Run git in the planted tree with `text` on its standard input.

        Returns:
            Its standard output, stripped.

        """
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=self.tree,
            env=self.env,
            input=text,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()


@pytest.fixture
def proposal(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Proposal:
    """Give each row its own Proposal.

    Returns:
        The row's Proposal.

    """
    return Proposal(
        tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd, store=store
    )


def test_no_proposal_feeds_nothing(proposal: Proposal) -> None:
    """With no origin/fuzz-corpus nothing is read, and nothing is written."""
    proposal.write("README.md", "x\n")
    assert proposal.proposed(proposal.tmp / "dest") == ([], "")
    assert not (proposal.tmp / "dest").exists()


def test_a_proposal_feeds_only_plain_one_segment_files(proposal: Proposal) -> None:
    """A file, an executable one; never a link, a crash, a subdirectory."""
    proposal.propose(
        {
            "fuzz/corpus/t/a": "a",
            "fuzz/corpus/t/run.sh": "b",
            "fuzz/corpus/t/oom-1": "c",
            "fuzz/corpus/t/timeout-1": "d",
            "fuzz/corpus/t/crash-1": "e",
            "fuzz/corpus/t/sub/x": "f",
            "fuzz/corpus/t/held": "new",
            "fuzz/corpus/t/two words": "g",
            "fuzz/corpus/other/z": "h",
        },
        links={"fuzz/corpus/t/link": "a"},
    )
    dest = proposal.tmp / "dest"
    dest.mkdir()
    (dest / "held").write_text("old")
    got, err = proposal.proposed(dest)
    assert (got, err) == (["a", "run.sh"], "")
    assert (dest / "held").read_text() == "old"


def test_a_repository_git_cannot_read_is_not_no_proposal(proposal: Proposal) -> None:
    """An unreadable config: git's refusal, never a search with no seeds."""
    proposal.propose({"fuzz/corpus/t/a": "a"})
    with (proposal.tree / ".git" / "config").open("a") as config:
        config.write("[core\n")
    proposal.enter("audit:fuzz")
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not say whether refs/remotes/origin/fuzz-corpus exists"
            r" \(exit 128\): fatal: bad config line "
        ),
    ):
        fuzz_search.proposed("fuzz/corpus/t", proposal.tmp / "dest")


def test_a_proposal_git_cannot_list_is_named(proposal: Proposal) -> None:
    """A proposal ref that names a commit git cannot compare: git's finding."""
    proposal.propose({"fuzz/corpus/t/a": "a"})
    objects = proposal.tree / ".git/objects"
    tree = proposal.git("rev-parse", "refs/remotes/origin/fuzz-corpus^{tree}").strip()
    (objects / tree[:2] / tree[2:]).unlink()
    assert proposal.unanswered().startswith(
        "audit:fuzz: git could not list fuzz/corpus/t/ on origin/fuzz-corpus"
        " (exit 128): "
    )


def test_a_proposed_file_that_cannot_be_written_is_named(proposal: Proposal) -> None:
    """A destination that is a file: red, naming the proposed path."""
    proposal.propose({"fuzz/corpus/t/a": "a proposed seed"})
    dest = proposal.tmp / "dest"
    dest.write_text("not a directory")
    got, err = proposal.proposed(dest)
    assert got is None
    assert err == (
        "audit:fuzz: could not write fuzz/corpus/t/a from origin/fuzz-corpus\n"
    )


def test_a_proposed_file_git_cannot_read_is_named(proposal: Proposal) -> None:
    """A blob missing from the store: git's finding, naming its path."""
    proposal.propose({"fuzz/corpus/t/a": "a proposed seed"})
    blob = proposal.git("rev-parse", "refs/remotes/origin/fuzz-corpus:fuzz/corpus/t/a")
    blob = blob.strip()
    (proposal.tree / ".git/objects" / blob[:2] / blob[2:]).unlink()
    assert proposal.unanswered().startswith(
        "audit:fuzz: git could not read fuzz/corpus/t/a from origin/fuzz-corpus"
        " (exit 128): "
    )


def test_a_proposal_under_a_dashed_directory_is_read(proposal: Proposal) -> None:
    """A directory starting `-` is a path to git, never an option."""
    proposal.propose({"-t/a": "a"})
    assert proposal.proposed(proposal.tmp / "dest", "-t") == (["a"], "")


def test_a_path_named_like_the_proposal_is_no_proposal(proposal: Proposal) -> None:
    """Only a commit at origin/fuzz-corpus is a proposal, never a file."""
    proposal.write("README.md", "x\n")
    named = proposal.tree / "refs/remotes/origin/fuzz-corpus^{commit}"
    named.parent.mkdir(parents=True)
    named.write_text("x")
    assert proposal.proposed(proposal.tmp / "dest") == ([], "")


def test_a_proposal_writes_no_name_outside_its_directory(proposal: Proposal) -> None:
    """`.`, `..` and a name holding a tab are skipped; dest is made."""
    proposal.write("README.md", "x\n")
    proposal.git("commit", "-qm", "base")
    proposal.propose_tree([".", "..", "a", "a\tb"])
    dest = proposal.tmp / "new" / "dest"
    assert proposal.proposed(dest) == (["a"], "")
    assert sorted(path.name for path in dest.iterdir()) == ["a"]
    assert (dest / "a").read_text() == "a"


def timing(kind: str, log: str, budget: int) -> str:
    """Read a planted log through the library's reader and timing line.

    The summary says when a run was still finding new code (item 5).

    Returns:
        The timing line.

    """
    read = fuzz_search.last_new_rust if kind == "rust" else fuzz_search.last_new_go
    return fuzz_search.timing(read(log), budget)


def test_a_rust_run_still_finding_at_the_end_says_so() -> None:
    """A last NEW at 290s of 300 is in the last quarter; at 100s it is not."""
    late = "0 #2\tINITED cov: 1\n100 #50\tNEW    cov: 2\n290 #90\tNEW    cov: 3\n"
    early = "0 #2\tINITED cov: 1\n100 #50\tNEW    cov: 2\n290 #90\tpulse  cov: 2\n"
    assert (
        timing("rust", late, 300)
        == "last new coverage at 290s of 300s: still finding new code when it stopped"
    )
    assert timing("rust", early, 300) == "last new coverage at 100s of 300s"


def test_a_run_ending_at_three_quarters_is_still_finding() -> None:
    """225s of 300 is the quarter's first second; 224s is before it."""
    assert timing("rust", "225 #9 NEW cov: 3\n", 300).endswith(
        "still finding new code when it stopped"
    )
    assert timing("rust", "224 #9 NEW cov: 3\n", 300) == (
        "last new coverage at 224s of 300s"
    )


def test_a_run_with_no_new_coverage_says_so() -> None:
    """No NEW line, no rising count: the whole budget found nothing."""
    assert timing("rust", "0 #2\tINITED cov: 1\n3 NEW #9\n", 300) == (
        "no new coverage in 300s"
    )
    go = "fuzz: elapsed: 3s, execs: 1 (0/sec), new interesting: 0 (total: 1)\n"
    assert timing("go", go, 300) == "no new coverage in 300s"


def test_a_go_run_still_finding_at_the_end_says_so() -> None:
    """Go's elapsed carries the time: 4m50s of 300 says so; 1m40s does not."""
    head = "fuzz: elapsed: 0s, gathering baseline coverage: 0/3 completed\n"
    late = (
        head
        + "fuzz: elapsed: 1m40s, execs: 9 (0/sec), new interesting: 2 (total: 5)\n"
        + "fuzz: elapsed: 4m50s, execs: 99 (0/sec), new interesting: 3 (total: 6)\n"
    )
    early = (
        head
        + "fuzz: elapsed: 1m40s, execs: 9 (0/sec), new interesting: 2 (total: 5)\n"
        + "fuzz: elapsed: 4m50s, execs: 99 (0/sec), new interesting: 2 (total: 5)\n"
    )
    assert (
        timing("go", late, 300)
        == "last new coverage at 290s of 300s: still finding new code when it stopped"
    )
    assert timing("go", early, 300) == "last new coverage at 100s of 300s"


def test_a_go_count_that_holds_and_then_rises_is_read_at_the_rise() -> None:
    """A progress line whose count holds is passed over, not the end."""
    log = (
        "fuzz: elapsed: 3s, execs: 9 (3/sec), new interesting: 2 (total: 5)\n"
        "fuzz: elapsed: 6s, execs: 18 (3/sec), new interesting: 2 (total: 5)\n"
        "fuzz: elapsed: 9s, execs: 27 (3/sec), new interesting: 3 (total: 6)\n"
    )
    assert timing("go", log, 300) == "last new coverage at 9s of 300s"


@pytest.mark.parametrize(
    ("duration", "secs"),
    [("9s", 9), ("1m3s", 63), ("1h0m2s", 3602), ("2.9s", 2), ("ms", 0), ("²s", 0)],
)
def test_a_go_duration_is_read_in_whole_seconds(duration: str, secs: int) -> None:
    """Hours, minutes and seconds, a fraction cut off; `²` no digit (#2422)."""
    assert fuzz_search.seconds(duration) == secs


@pytest.mark.parametrize("duration", ["1.2.3s", f"{'9' * 400}s"])
def test_a_go_duration_whose_number_is_none_is_refused(duration: str) -> None:
    """Named, never a traceback (#3664)."""
    with pytest.raises(findings.RefusedError) as refused:
        fuzz_search.seconds(duration)
    assert str(refused.value) == f"could not read the Go duration '{duration}'"


def test_a_number_past_any_clock_is_no_progress_line() -> None:
    """A target may print one: passed over, never a traceback (#3664)."""
    most, past = "9" * 19, "9" * 20
    rust = f"{most} #1 NEW\n{past} #2 NEW\n{'9' * 5000} #3 NEW\n"
    assert fuzz_search.last_new_rust(rust) == int(most)
    line = "fuzz: elapsed: {}s, execs: 1, new interesting: {} (total: 1)\n"
    go = line.format(1, most) + line.format(2, past) + line.format(3, "9" * 5000)
    assert fuzz_search.last_new_go(go) == 1


@pytest.mark.parametrize(
    ("ask", "garbled"),
    [
        pytest.param(fuzz_search_rust.targets, "cargo fuzz list", id="cargo"),
        pytest.param(fuzz_search_rust.nightly, "rustup toolchain list", id="rustup"),
        pytest.param(
            lambda: fuzz_search_go.targets(["go.mod"], Path("/repo")),
            "go list ./...",
            id="go",
        ),
        pytest.param(
            lambda: fuzz_measure.go("leg", ".", "p", "FuzzA", Path(os.devnull)),
            "go list -deps",
            id="go-deps",
        ),
        pytest.param(
            lambda: fuzz_measure.go("leg", ".", "p", "FuzzA", Path(os.devnull)),
            "go tool cover",
            id="go-cover",
        ),
    ],
)
def test_an_answer_that_is_no_utf_8_is_refused(
    ask: Callable[[], object], garbled: str
) -> None:
    """What the search reads an answer from, never a traceback (#3664)."""

    def answer(call: Call) -> Answer:
        asked = " ".join(call.argv).startswith(garbled)
        return Answer(out=b"\xff\n" if asked else b"x.org/p\n")

    with (
        answering(answer, FUZZ_TOOLCHAIN=NIGHTLY) as tools,
        pytest.raises(decoded.UndecodableError) as refused,
    ):
        ask()
    assert str(refused.value) == "not UTF-8: byte 0 cannot be decoded"
    assert " ".join(tools.calls[-1].argv).startswith(garbled)


def test_a_directory_go_names_that_is_no_path_is_refused() -> None:
    """Named by its package, never a traceback where it is joined (#3664)."""
    said = {"./...": b"x.org/p\n", "x.org/p": b"FuzzA\n"}

    def answer(call: Call) -> Answer:
        placing = "{{.Dir}}" in call.argv
        return Answer(out=b"/repo/a\0b\n" if placing else said[call.argv[-1]])

    with answering(answer), pytest.raises(decoded.UndecodableError) as refused:
        fuzz_search_go.targets(["go.mod"], Path("/repo"))
    assert str(refused.value) == "go list's directory of x.org/p is not a path"


def test_the_rust_search_is_read_through_the_stamping_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each line is prefixed with whole seconds since the run began."""
    ticking(monkeypatch, 2.75)
    log = tmp_path / "log"
    status = fuzz_search.teed(
        ["bash", "-c", "printf 'a\\nb'; exit 3"], log, stamped=True
    )
    assert status == 3
    assert log.read_text() == "2 a\n5 b\n"
    assert capfd.readouterr().out == "2 a\n5 b\n"
    assert fuzz_search.teed(["bash", "-c", "echo c"], log) == 0
    assert log.read_text() == "c\n"


def test_a_summary_that_cannot_be_written_is_named(
    tmp_path: Path,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The line is printed, and the file it could not reach is named."""
    as_task("audit:fuzz")
    blocked = tmp_path / "file"
    blocked.write_text("")
    monkeypatch.setenv("ORG_FUZZ_SUMMARY", str(blocked / "summary.md"))
    fuzz_search.summary("- line")
    out, err = capfd.readouterr()
    assert out == "- line\n"
    assert err == f"audit:fuzz: could not write the summary to {blocked}/summary.md\n"


def test_the_stage_is_made_where_it_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ORG_FUZZ_CANDIDATES is made, parents and all."""
    named = tmp_path / "a" / "b"
    monkeypatch.setenv("ORG_FUZZ_CANDIDATES", str(named))
    assert fuzz_search.stage_dir() == named
    assert named.is_dir()


def test_a_stage_that_cannot_be_made_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file where the stage is named: its refusal, never a traceback (#3664)."""
    named = tmp_path / "file"
    named.touch()
    monkeypatch.setenv("ORG_FUZZ_CANDIDATES", str(named))
    with pytest.raises(findings.RefusedError) as refused:
        fuzz_search.stage_dir()
    assert str(refused.value) == f"could not make the stage {named}: File exists"


def test_the_commands_take_no_arguments(capfd: pytest.CaptureFixture[str]) -> None:
    """An argument is argparse's usage error, never a silent search."""
    for main in COMMANDS.values():
        with pytest.raises(SystemExit) as exit_info:
            main(["--x"])
        assert exit_info.value.code == support.USAGE
    assert "unrecognized arguments: --x" in capfd.readouterr().err


def test_the_search_s_errors_and_undecodable_bytes_reach_its_log(
    tmp_path: Path, piped: Callable[[], io.BytesIO]
) -> None:
    """The search's stderr is logged too; a byte no UTF-8 holds is its escape."""
    log = tmp_path / "log"
    pipe = piped()
    script = "printf 'a\\n'; printf 'b\\rc\\377\\n' >&2"
    assert fuzz_search.teed(["bash", "-c", script], log) == 0
    assert log.read_bytes() == b"a\nb\rc\\xff\n"
    # Each line is on the pipe as it comes, not when the run ends.
    assert pipe.getvalue() == b"a\nb\\rc\\xff\n"


def test_a_summary_line_is_on_the_pipe_and_in_the_file_it_makes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, piped: Callable[[], io.BytesIO]
) -> None:
    """ORG_FUZZ_SUMMARY's directory is made, parents and all."""
    named = tmp_path / "a" / "b" / "summary.md"
    monkeypatch.setenv("ORG_FUZZ_SUMMARY", str(named))
    pipe = piped()
    fuzz_search.summary("- line")
    assert pipe.getvalue() == b"- line\n"
    assert named.read_text() == "- line\n"


def test_an_empty_rust_corpus_raises_its_refusal(measure: Measure) -> None:
    """The measurement raises its finding; it writes nothing itself (#2706)."""
    measure.rust()
    corpus = measure.tree / "fuzz/corpus/parse_marker"
    (corpus / "seed").unlink()
    measure.enter("audit:fuzz")
    with pytest.raises(findings.RefusedError) as refused:
        fuzz_measure.rust("fuzz-x", "parse_marker", corpus, measure.tmp / "m.log")
    said = refused.value
    assert (str(said), said.subject, said.detail, said.status) == (
        "fuzz-x: fuzz target 'parse_marker' has no committed corpus — a",
        "",
        (
            (
                "measurement that reads nothing must not decide what the search"
                " keeps (lint:fuzz-build names the remedy)"
            ),
        ),
        1,
    )
    assert measure.capfd.readouterr() == ("", "")


def test_a_file_that_cannot_be_staged_raises_its_refusal(tmp_path: Path) -> None:
    """A stage that is a file: the refusal names the file and its path."""
    blocked = tmp_path / "stage"
    blocked.write_text("")
    with pytest.raises(findings.RefusedError) as refused:
        fuzz_search.stage(tmp_path / "a", blocked, "fuzz/corpus/x/a")
    said = refused.value
    assert (str(said), said.subject, said.detail, said.status) == (
        f"could not stage {tmp_path / 'a'} at fuzz/corpus/x/a",
        "",
        (),
        1,
    )


def test_a_candidate_that_cannot_be_added_raises_its_refusal(rule: Select) -> None:
    """A candidate that is gone: the selection raises, naming it and the corpus."""
    gone = rule.finds / "a"
    rule.enter("audit:fuzz")
    with pytest.raises(findings.RefusedError) as refused:
        fuzz_search.select(
            "fuzz-x", rule.tmp / "corpus", lambda: "10", lambda _: None, [gone]
        )
    said = refused.value
    assert (str(said), said.subject, said.status) == (
        f"could not add {gone} to {rule.tmp / 'corpus'}",
        "",
        1,
    )
    assert not any((rule.tmp / "corpus").iterdir())


def test_an_unknown_target_raises_its_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FUZZ_TARGET naming nothing: the refusal names it, the package and the remedy."""
    monkeypatch.setenv("FUZZ_PACKAGE", "cmd/x")
    with pytest.raises(findings.RefusedError) as refused:
        fuzz_search.unknown("FuzzLoad", "of this tree's Go packages")
    said = refused.value
    assert (str(said), said.subject, said.status) == (
        (
            "FUZZ_TARGET 'FuzzLoad' in 'cmd/x' is no fuzz target of this"
            " tree's Go packages"
        ),
        "",
        1,
    )
    assert len(said.detail) == 2


def test_a_missing_cargo_fuzz_raises_its_refusal(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No cargo-fuzz on PATH: the toolchain check raises with its remedy."""
    (tmp_path / "mise.fuzz.toml").touch()
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    with pytest.raises(findings.RefusedError) as refused:
        fuzz_search_rust.toolchain()
    said = refused.value
    assert (str(said), said.subject, said.detail, said.status) == (
        "cargo-fuzz missing — the belt pins it lazy; install it by name:",
        "",
        ("  MISE_ENV=rust,fuzz mise install cargo:cargo-fuzz",),
        1,
    )


def test_a_failing_target_listing_raises_its_refusal(search_case: SearchCase) -> None:
    """`cargo fuzz list` failing: the listing raises, cargo's words above it."""
    search_case.rust()
    search_case.env["STUB_LIST_FAIL"] = "1"
    search_case.enter("audit:fuzz")
    with pytest.raises(findings.RefusedError) as refused:
        fuzz_search_rust.targets()
    said = refused.value
    assert (str(said), said.subject, said.detail, said.status) == (
        "cargo fuzz list failed (above)",
        "",
        (),
        1,
    )
