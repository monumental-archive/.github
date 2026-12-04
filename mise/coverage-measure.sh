#!/usr/bin/env bash
# Measure statement coverage, one line per language leg. Org canon — the
# shared half of #652.
#
# `coverage:check` enforces this number, the release path derives the
# floor from it, and the badge job uploads the reports written here by
# the gate's own run (#1528) — so there is ONE measurement with one set
# of flags rather than several that agree until they do not. That is
# not a hypothetical shape: a second hardcoded `--workspace` beside
# coverage:check's drifted from it the instant a repository excluded
# a member, and reddened main (#316); and a second `go test -coverprofile`
# without `-coverpkg` handed Codecov 94.9% while the gate held the same
# tree to a floor derived from 95.4% (#707, measured on stele). The
# badge job's own re-measurement, with a smaller toolset than the
# gate's, hung on main for a day (#1528).
#
# Every leg that runs writes the report Codecov parses beside its
# number: coverage.txt (go), lcov.info (rust), coverage.xml (python),
# lcov-typescript.info (typescript). Never in the working tree (#1628):
# a `.gitignore` is the repository's file, so a report left there is
# one `git add -A` from a commit. They go into ORG_COVERAGE_REPORTS,
# which the gate job names so its artifact step can keep them; unset,
# into a scratch directory outside the repository, removed on exit.
#
# Prints `<leg> <percent>` on stdout, one line per language the tree
# tracks and nothing else; every tool's own output goes to stderr, so a
# caller may read stdout as data. A tree with no measurable language
# prints nothing and exits 0 — measuring is not adoption.
#
# Measurable, per leg: `go.mod` (go), `Cargo.toml` (rust), and tracked
# `*.py` plus a `test` task (python, #1331). Python carries no manifest
# that says "there is a suite", so the repository's own `test` task is
# that statement — a tree that tracks a helper script and tests nothing
# has no corpus to hold a floor over. A tracked root `package.json`
# whose lockfile pins vitest measures the typescript leg (#1357); any
# other runner is named and skipped, never guessed at. The `probe`
# selector prints the
# leg names that apply, one per line, without measuring anything: it is
# how the `coverage:*` tasks and the release path decide applicability,
# so "which languages does this tree measure" has one answer here rather
# than a manifest list copied into each guard.
#
# `rust-branches` (#1359) is a leg of its own and never part of `all`:
# branch instrumentation needs a nightly, and the gate runs none. It
# measures on the dated nightly the repository declares as
# FUZZ_TOOLCHAIN, with a build and a command of its own: an instrumented
# nightly build cannot share the gate's stable run (#1653). It reads the
# same surface as the `rust` leg — the llvm-tools assertion and the pgrx
# extensions held out, one function below, not a copy — and prints
# `rust-branches <percent>` for the Monday audit and `coverage:adopt`.
#
# The python, plpgsql and typescript legs run no suite (#1667, #2105). The repository's own
# `test` task runs once, through mise, and its test command runs through
# `"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}/belt" measured`, which measures where the suite runs and
# writes into the run's directory, ORG_COVERAGE_RUN (coverage_run.py).
# These legs read that directory after `test` has ended, which the
# `coverage:*` tasks order by depending on `test`.
#
# `plpgsql` (#1547) measures PL/pgSQL through plpgsql_check, in a
# database only the repository's suite has. It makes no search of the
# tree (#1666): `measured` sets ORG_PLPGSQL_COVERAGE, naming a
# directory in the run's where each of the suite's teardowns writes its
# database's report, and a report written means the leg reported:
# `plpgsql <percent>` and `plpgsql-branches <percent>`, merged across
# every database (#2163); over more than one database the branch leg
# prints `plpgsql-branches not-held`, which coverage_floor.py holds
# nothing against and leaves the floor as it stands (#2169). Which
# legs a floor holds is the floor's own record (`legs:`), and
# coverage:check reds a recorded leg that reported nothing. The reading and the refusals are
# plpgsql_coverage.py's.
#
# `pgrx` (#1656) is not part of `all` either. A pgrx extension's code
# runs inside the Postgres backend, so only its own suite can cover it,
# and that suite is `test:pgrx`, which measures each major's run itself
# and holds it to the floor in the gate. `all` therefore leaves the
# extension crates out of the rust leg (their lines would read as zero)
# and names the `pgrx-pgNN` legs `test:pgrx` owns; the `pgrx` selector
# runs `belt pgrx-test measure` for every declared major and
# prints its `pgrx-pgNN <percent>` lines, for `coverage:adopt` and the
# release path, which derive the floor.
#
# Invoked directly, never through a nested `mise run`: a nested mise
# inside a task races the parallel lint fan-out and fails to resolve its
# own lockfile, which made `mise run ci` unrunnable locally (#82).
set -euo pipefail

# The writer beside this file, found with no command run (#1934).
org__here=${BASH_SOURCE[0]%/*}
[[ ${org__here} != "${BASH_SOURCE[0]}" ]] || org__here=.
# shellcheck source=mise/findings.sh
. "${org__here}/findings.sh"
unset org__here

: "${ORG_PYTHON:?unset — the belt Python (CI: the canon action; local: the belt [env])}"

# The caller's name, so a remedy printed here names the task the session
# actually ran.
label="${1:-coverage:measure}"
# The task this script reports for, where mise named none (#1934).
org_task "${label}"
belt_dir=$(dirname "${BASH_SOURCE[0]}")

# Which language legs to run. Default `all`: every caller that reads
# the percentages wants them all, because every leg is held to a floor
# of its own (#2143). A single leg's selector measures that leg alone.
# `reports` measures every leg and then names the reports it wrote,
# below.
legs="${2:-all}"
case "${legs}" in
  all | go | rust | rust-export | rust-branches | pgrx | pgrx-majors | python | typescript | plpgsql | probe | reports) ;;
  *)
    why="unknown leg selector '${legs}' — expected all, go, rust,"
    why+=" rust-export, rust-branches, pgrx, pgrx-majors, python, typescript, plpgsql, probe or reports"
    org_finding "" "${why}"
    exit 1
    ;;
esac

# The upload reports, one per leg, in the order the badge job lists them
# (#1528). `reports` runs an `all` measurement into the same directory,
# prints its leg lines, then `<label>: upload <paths>` last, the line
# the gate log carries, naming the files that run wrote. It refuses a
# run that measured nothing, and one that wrote no report: a leg that
# ran and left none is refused where it happened (#1386). One process
# owns the directory, so a scratch one outlives the measurement that
# fills it and the listing that reads it, and no longer.
#
# Every leg is in exactly one of the two lists below. A leg in
# `formatless` has no format Codecov reads (#1547: plpgsql_check numbers
# lines within a function, never within a file), so it is named and
# never counted as a writer: where every leg measured is formatless the
# step says so and passes, and the badge job finds no artifact and
# skips, as it does for a tree without a floor.
reports=(lcov.info lcov-typescript.info coverage.txt coverage.xml)
formatless=(plpgsql plpgsql-branches)
# The leg lines a `reports` run printed, as a file in the same
# directory: what the gate keeps for the release job (#1622).
figures=coverage-figures.txt
if [[ ${legs} != probe && ${legs} != pgrx-majors ]]; then
  # Completion-guarded (#1233): on bash 3.2 a script with an EXIT trap
  # that dies on an unset variable would otherwise exit 0. One trap for
  # every directory the run makes: the legs below only set theirs.
  cleanup() { rm -rf "${scratch:-}"; }
  rc=0
  trap 'rc=$?; cleanup; [ -n "${org_done:-}" ] || [ "${rc}" -ne 0 ] || rc=1; exit "${rc}"' EXIT
  out=${ORG_COVERAGE_REPORTS:-}
  if [[ -z ${out} ]]; then
    scratch=$(mktemp -d)
    out=${scratch}
  fi
  mkdir -p "${out}"
  out=$(cd "${out}" && pwd)
fi
if [[ ${legs} == reports ]]; then
  # The directory is the belt's by definition, so a report an earlier
  # run left in a named one is cleared: the list is this run's.
  for f in "${reports[@]}" "${figures}"; do rm -f -- "${out:?}/${f}"; done
  # A reader sweeps the run directories earlier runs left (coverage_run.py).
  "${ORG_PYTHON}" -I "${belt_dir}/../belt" coverage-run sweep "${ORG_COVERAGE_RUN:-}"
  measured=$(ORG_COVERAGE_REPORTS="${out}" "${BASH}" "${BASH_SOURCE[0]}" "${label}" all) || exit 1
  if [[ -z ${measured} ]]; then
    # A floor that records its legs names each one this run lost (#1666),
    # which is the case a repository most needs named; the generic line
    # is for a floor with no record.
    "${ORG_PYTHON}" -I "$(dirname "${BASH_SOURCE[0]}")/../belt" \
      coverage-floor hold --label "${label}" --job gate < /dev/null || exit 1
    org_finding "" "no leg was measured — a check that reads nothing must not pass"
    exit 1
  fi
  # The leg lines themselves, beside the reports (#1622): the gate keeps
  # them for the release job, which derives the floor from this
  # measurement instead of measuring the same commit again.
  printf '%s\n' "${measured}" > "${out}/${figures}"
  files="" named="" writers=""
  for f in "${reports[@]}"; do
    [[ ! -f ${out}/${f} ]] || files="${files:+${files},}${out}/${f}"
  done
  while read -r leg _; do
    if [[ " ${formatless[*]} " == *" ${leg} "* ]]; then
      named="${named:+${named}, }${leg}"
    else
      writers=1
    fi
  done <<< "${measured}"
  [[ -z ${named} ]] || echo "${label}: ${named}: no upload format, not counted as a report writer" >&2
  if [[ -z ${files} && -z ${writers} ]]; then
    printf '%s\n' "${measured}"
    echo "${label}: upload none — every leg measured has no upload format (${named})"
    org_done=1
    exit 0
  fi
  if [[ -z ${files} ]]; then
    org_finding "" "the legs measured wrote no report — nothing for the badge to upload"
    exit 1
  fi
  printf '%s\n' "${measured}"
  echo "${label}: upload ${files}"
  org_done=1
  exit 0
fi

# The repository's own `test` task, as mise resolved it, or nothing. Read
# with `mise tasks info --json`, the read-only query other belt tasks
# already make from inside a task — not a nested `mise run`, which is
# the #82 race. Guarded, not left to errexit: a mise that cannot answer
# means no test task, and the leg says so rather than dying mute.
# Tracked files are read from a work tree; outside one there are none,
# and inside one a listing that fails is red, never a shorter list.
in_tree=""
git rev-parse --is-inside-work-tree > /dev/null 2>&1 && in_tree=1
python_test=""
tracked_py=()
if [[ -n ${in_tree} ]]; then
  org_tracked_read tracked_py '*.py'
fi
if [[ -n ${tracked_py[0]+set} ]]; then
  python_test=$(mise tasks info test --json 2> /dev/null) || python_test=""
fi

# The JavaScript runner and its coverage provider, read from the root
# package.json and its lockfile (#1357): `vitest <provider>`,
# `unsupported <runner>`, or nothing.
tracked_js=()
if [[ -n ${in_tree} ]]; then
  org_tracked_read tracked_js package.json pnpm-lock.yaml package-lock.json yarn.lock bun.lock
fi
ts_runner=""
if [[ -n ${tracked_js[0]+set} ]]; then
  ts_runner=$("${ORG_PYTHON}" -I "$(dirname "${BASH_SOURCE[0]}")/../belt" coverage-js-runner runner "${tracked_js[@]}") || exit 1
fi
# The leg measures the repository's own `test` task (#1357 item 2), so a
# vitest tree with no `test` task has no suite the gate runs: it skips
# clean, as a Python tree with no `test` task does.
ts_test=""
if [[ ${ts_runner} == vitest\ * ]]; then
  ts_test=${python_test}
  [[ -n ${ts_test} ]] || ts_test=$(mise tasks info test --json 2> /dev/null) || ts_test=""
fi

# The legs the floor's record names (#1666). Discovery
# (ORG_COVERAGE_DISCOVER, coverage:adopt) probes plpgsql wherever a
# `test` task exists: the suite's run is how a PL/pgSQL leg is first
# found and recorded.
recorded=$("${ORG_PYTHON}" -I "$(dirname "${BASH_SOURCE[0]}")/../belt" coverage-floor legs 2> /dev/null) || recorded=""
test_task=${python_test}
if [[ -z ${test_task} && -n ${ORG_COVERAGE_DISCOVER:-} ]]; then
  test_task=$(mise tasks info test --json 2> /dev/null) || test_task=""
fi

if [[ ${legs} == probe ]]; then
  ! org_tracked_has go.mod || echo go
  ! org_tracked_has Cargo.toml || echo rust
  [[ -n ${python_test} ]] && echo python
  case "${ts_runner}" in
    vitest\ *) [[ -z ${ts_test} ]] || echo typescript ;;
    unsupported\ *)
      echo "${label}: typescript: ${ts_runner#unsupported } is not a runner the leg supports (vitest), skipped" >&2
      ;;
    *) ;;
  esac
  if [[ -n ${ORG_COVERAGE_DISCOVER:-} && -n ${test_task} ]]; then
    echo plpgsql
  fi
  # A leg the record names is probed whether or not the tree still shows
  # it: the run then measures none of it, and coverage:check reds it by
  # name rather than skipping (#1666).
  while read -r leg; do
    [[ -z ${leg} ]] || echo "${leg%-branches}"
  done <<< "${recorded}"
  exit 0
fi

# EVERY tracked language measures its own leg, because each leg is held
# to a floor of its own (#2143) and a leg not measured is held to
# nothing: a mixed repository that measured Rust alone once reported
# "floor held" over a language nothing had measured (#392).
if org_tracked_has go.mod && [[ ${legs} =~ ^(all|go)$ ]]; then
  if ! command -v go > /dev/null; then
    org_finding "" "go.mod present but go missing — pin go in mise.toml"
    exit 1
  fi
  # The repository's own `test` run, measured where it ran (#1651, #1667):
  # `measured` appended the cover flags and go-test-exec to the GOFLAGS
  # the test command had, so the figure is the run the gate trusts, with
  # its -race and its own flags, and the suite runs once. Every test
  # process wrote its counters into the run's `go` directory, and
  # `go tool covdata` merges them into one profile here.
  #
  # -coverpkg=./... (#652). Without it a statement exercised only by a
  # NEIGHBOURING package's tests scores uncovered, so the gate enforces a
  # number below what the tests prove — measured at 0.5 points and 51
  # statements on stele, which is a floor's worth of understatement in a
  # repository whose floor is the point.
  go_test=$(mise tasks info test --json 2> /dev/null) || go_test=""
  if [[ -n ${go_test} ]]; then
    counters=("${ORG_COVERAGE_RUN:-/nonexistent}"/go/covcounters.*)
    if [[ -z ${ORG_COVERAGE_RUN:-} || ! -e ${counters[0]} ]]; then
      # shellcheck disable=SC2016  # the remedy names the variable, unexpanded
      org_finding "" "the test task ran no measured Go — its test command runs" \
        'through "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}/belt" measured (#1651), or no suite ran under mise'
      exit 1
    fi
    go tool covdata textfmt -i="${ORG_COVERAGE_RUN}/go" -o="${out}/coverage.txt" >&2
  else
    # No `test` task: nothing says what the repository's suite is, so the
    # leg measures `go test ./...` itself, and says so.
    echo "${label}: go: no test task: measuring \`go test ./...\`" >&2
    go test ./... -coverpkg=./... -coverprofile="${out}/coverage.txt" -covermode=atomic >&2
  fi
  go_pct=$(go tool cover -func="${out}/coverage.txt" | awk '/^total:/ { sub(/%/, "", $3); print $3 }')
  if [[ -z ${go_pct} ]]; then
    org_finding "" "could not read a total from the Go profile — a" \
      "measurement that reads nothing must not become a floor"
    exit 1
  fi
  echo "go ${go_pct}"
fi

# The workspace's pgrx extensions, from gate_surface.py, the derivation
# every pgrx task reads (#813): sets `pgrx_names` (space-separated crate
# names), `pgrx_majors` (one major per line, sorted), `pgrx_dirs` (each
# extension's directory relative to the workspace root, one per line),
# `workspace_root` and `target_directory`. Empty in a workspace with
# none, which pays for one `cargo metadata`.
pgrx_surface() {
  local metadata surface record spec kind majors dir
  pgrx_names=""
  pgrx_majors=""
  pgrx_dirs=""
  metadata=$(cargo metadata --no-deps --format-version 1 --locked) || exit 1
  workspace_root=$(jq -r '.workspace_root // empty' <<< "${metadata}") || exit 1
  target_directory=$(jq -r '.target_directory // empty' <<< "${metadata}") || exit 1
  surface=$("${ORG_PYTHON}" -I "${belt_dir}/../belt" gate-surface <<< "${metadata}") || exit 1
  while IFS=$'\t' read -r record spec kind majors dir; do
    [[ ${record} == crate && ${kind} == pgrx ]] || continue
    pgrx_names="${pgrx_names} ${spec%@*}"
    pgrx_majors="${pgrx_majors}${pgrx_majors:+,}${majors}"
    pgrx_dirs="${pgrx_dirs}${dir}"$'\n'
  done <<< "${surface}"
  pgrx_majors=$(tr ',' '\n' <<< "${pgrx_majors}" | sed '/^$/d' | sort -un)
}

# `pgrx-majors` (#1692) prints the majors the `pgrx` selector measures,
# one per line, from the same derivation, and measures nothing: the
# release path reads each major's figure the gate's pgrx job kept, and
# needs the list to know it read them all. Nothing in a tree with no
# extension.
if [[ ${legs} == pgrx-majors ]]; then
  if org_tracked_has Cargo.toml; then
    pgrx_surface
    [[ -z ${pgrx_majors} ]] || printf '%s\n' "${pgrx_majors}"
  fi
  exit 0
fi

# regex_quote <text>: the text as a regex matching it literally, every
# metacharacter of the regex crate's syntax escaped (`--ignore-filename-
# regex` is read by cargo-llvm-cov, in Rust).
regex_quote() {
  local text="$1" quoted="" char i
  for ((i = 0; i < ${#text}; i++)); do
    char=${text:i:1}
    case "${char}" in
      [][\\.*^\$+?\(\){}\|]) quoted+="\\${char}" ;;
      *) quoted+=${char} ;;
    esac
  done
  printf '%s' "${quoted}"
}

# The Rust measurement surface, shared by the `rust` and `rust-branches`
# legs (#1359): the llvm-tools assertion for the toolchain the leg runs
# on, and the pgrx extensions held out. Sets `excludes` (rust-branches'
# `--exclude` list) and pgrx_surface's variables. The toolchain is empty
# for the repository's stable pin.
rust_surface() {
  local toolchain="$1" name
  # COVERAGE_EXCLUDE is removed (#1653). The rust leg measures what the
  # test task's own command builds, so a member it leaves out is left out
  # by that command, where a reviewer reads it; a second list beside it
  # is a second statement of the same surface, which drifts. Refused by
  # name in both legs, whatever it names.
  if [[ -n ${COVERAGE_EXCLUDE:-} ]]; then
    org_finding "" "COVERAGE_EXCLUDE is set (${COVERAGE_EXCLUDE}) — it is removed (#1653):" \
      "the rust leg measures what the test task's own command builds, so the command" \
      "says what it leaves out (cargo test --workspace --exclude <member>); delete" \
      "the variable from mise.toml's [env] (a pgrx extension needs no line: test:pgrx" \
      "measures it)"
    exit 1
  fi
  llvm_tools "${toolchain}"
  # A pgrx extension is measured by its own suite, `test:pgrx`, and never
  # here (#1656): its functions run in the Postgres backend, which this
  # run does not collect from, so every one of its lines read as zero
  # (#1652). It leaves this leg's surface, so its lines are counted once,
  # by the leg that can cover them — and this leg needs no Postgres.
  pgrx_surface
  excludes=""
  for name in ${pgrx_names}; do excludes="${excludes} --exclude ${name}"; done
}

# llvm_tools <toolchain>: assert the llvm-tools component on the
# toolchain a leg runs on (empty: the repository's stable pin). No
# task-time rustup, by rule: a component installed mid-run races every
# other task driving the toolchain (measured twice on the lab's v0.18.0
# release PR, #117). llvm-tools is a declared build input — pinned in
# the repository's mise.toml, installed before any task runs — and this
# asserts it with a remedy, never installs it.
llvm_tools() {
  local toolchain="$1" installed
  installed=$(rustup component list --installed ${toolchain:+--toolchain "${toolchain}"} 2> /dev/null) || installed=""
  if ! grep -q "^llvm-tools" <<< "${installed}"; then
    local when="(installed with the toolchain, before tasks run — never mid-run)"
    if [[ -z ${toolchain} ]]; then
      org_finding "" "llvm-tools component missing — declare it with the" \
        'rust pin in mise.toml: rust = { version = "1.xx.x", components = "llvm-tools" }' \
        "${when}"
    else
      org_finding "" "llvm-tools component missing on ${toolchain} — declare it with" \
        "the nightly's pin in mise.toml:" \
        "  { version = \"${toolchain}\", components = \"rust-src,llvm-tools\" }" \
        "${when}"
    fi
    exit 1
  fi
}

# A SPLIT TEST LEG (#2160) measures Rust on every row that ran a cargo,
# and a row's profiles need that row's own instrumented binaries to be
# read. So each such row renders its own report, `rust-export`, into
# the run directory it keeps (`rust-lcov.info`, the same report and the
# same pgrx paths left out as below; a row that built no Rust writes
# none and says so), and the coverage job's merge (coverage_merge.py)
# adds the rows' reports line by line into one `rust-lcov.info`, which
# this leg then reads in place of a report of profiles.
merged_rust=""
if [[ -n ${ORG_COVERAGE_RUN:-} && -f ${ORG_COVERAGE_RUN}/rust-lcov.info && ${legs} != rust-export ]]; then
  merged_rust=${ORG_COVERAGE_RUN}/rust-lcov.info
fi
if org_tracked_has Cargo.toml && [[ ${legs} =~ ^(all|rust|rust-export)$ ]]; then
  rust_surface ""
  # The repository's own `test` run, measured where it ran (#1653): its
  # test command ran through `measured`, which instrumented every cargo it
  # started into the directory coverage_run.py derives, so the figure
  # is the build the gate tests, its features and doctests counted, and
  # the suite runs once. This leg builds and runs nothing: under the same
  # environment, `cargo llvm-cov report` renders what that run wrote.
  # coverage:check depends on `test`, so a suite that failed never
  # reaches here: `report` itself exits 0 after a failed run (probed), and
  # a lower figure from a failed suite could become a floor.
  #
  rust_env=$("${ORG_PYTHON}" -I "${belt_dir}/../belt" coverage-run rust-env "${label}") || exit 1
  eval "${rust_env}"
  # Profiles count only when this run's `measured` made its marker: the
  # profiles of an earlier run whose command no longer runs through it
  # would otherwise read as this one's.
  if [[ ${legs} == rust-export ]] && { [[ -z ${ORG_COVERAGE_RUN:-} || ! -d ${ORG_COVERAGE_RUN}/rust ]] \
    || ! compgen -G "$(dirname "${LLVM_PROFILE_FILE:-/nonexistent/x}")/*.profraw" > /dev/null; }; then
    echo "${label}: rust-export: this row ran no measured Rust, nothing to keep" >&2
    org_done=1
    exit 0
  fi
  if [[ -z ${merged_rust} ]] && { [[ -z ${ORG_COVERAGE_RUN:-} || ! -d ${ORG_COVERAGE_RUN}/rust ]] \
    || ! compgen -G "$(dirname "${LLVM_PROFILE_FILE:-/nonexistent/x}")/*.profraw" > /dev/null; }; then
    # shellcheck disable=SC2016  # the remedy names the variable, unexpanded
    org_finding "" "the test task ran no measured Rust — its test command runs" \
      'through "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}/belt" measured (#1653), or no suite ran under mise'
    exit 1
  fi
  # The extension's files leave the report by path (#1656): `report`
  # takes no `--exclude`, and the command may well have built it. Each
  # extension's directory under the workspace root, every regex
  # metacharacter escaped; the root package's own targets where the
  # extension is the root package.
  ignore=()
  while IFS= read -r dir; do
    [[ -n ${dir} && ${dir} != - ]] || continue
    if [[ ${dir} == . ]]; then
      at=$(regex_quote "${workspace_root}")
      ignore+=(--ignore-filename-regex "^${at}/(src|tests|benches|examples)/|^${at}/build\.rs$")
    else
      at=$(regex_quote "${workspace_root}/${dir}")
      ignore+=(--ignore-filename-regex "^${at}/")
    fi
  done <<< "${pgrx_dirs}"
  if [[ ${legs} == rust-export ]]; then
    cargo llvm-cov report ${ignore[@]+"${ignore[@]}"} --lcov --output-path "${ORG_COVERAGE_RUN}/rust-lcov.info" >&2
    echo "${label}: rust-export: kept ${ORG_COVERAGE_RUN}/rust-lcov.info" >&2
    org_done=1
    exit 0
  fi
  if [[ -n ${merged_rust} ]]; then
    cp "${merged_rust}" "${out}/lcov.info"
  else
    cargo llvm-cov report ${ignore[@]+"${ignore[@]}"} --lcov --output-path "${out}/lcov.info" >&2
  fi
  # The number is read out of lcov.info, the report Codecov receives
  # (#1528): one run is both the floor's measurement and the badge's
  # upload. Lines found and hit (LF, LH) summed over every file are the
  # json summary's `.data[0].totals.lines` count and covered: measured
  # equal on a two-member workspace, 7/17 whole and 5/11 with one member
  # excluded.
  rust_pct=$(awk -F: '
    $1 == "LF" { found += $2 }
    $1 == "LH" { hit += $2 }
    END { if (found > 0) printf "%.16g\n", hit * 100 / found }
  ' "${out}/lcov.info" 2> /dev/null) || rust_pct=""
  if [[ -z ${rust_pct} ]]; then
    org_finding "" "could not read a total from the Rust report — a" \
      "measurement that reads nothing must not become a floor"
    exit 1
  fi
  echo "rust ${rust_pct}"
  # The legs the gate holds elsewhere, named so a reader of this run sees
  # the extension is measured, not missing.
  for one in ${pgrx_majors}; do
    echo "${label}: pgrx-pg${one}: measured and held by test:pgrx" >&2
  done
fi

if org_tracked_has Cargo.toml && [[ ${legs} == pgrx ]]; then
  # test:pgrx's own run (belt/pgrx_test.py), every declared major, its
  # leg lines kept on stdout and everything else sent to stderr.
  ORG_PGRX_MAJOR="" "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}/belt" pgrx-test measure \
    | awk '/^pgrx-pg[0-9]+ [0-9.]+$/ { print; next } { print > "/dev/stderr" }'
fi

if org_tracked_has Cargo.toml && [[ ${legs} == rust-branches ]]; then
  # The nightly is DECLARED by the repository, never discovered — the
  # audit:fuzz rule, and the same pin: no second nightly for the belt to
  # keep in step. A leg that used whatever nightly a machine happened to
  # have would vary its figure by machine.
  if [[ -z ${FUZZ_TOOLCHAIN:-} ]]; then
    org_finding "" "FUZZ_TOOLCHAIN is not declared — Rust branch coverage needs a nightly" \
      "(cargo llvm-cov --branch passes -Z flags stable refuses). Declare the dated" \
      "nightly in this repo's mise.toml, both toolchains under one rust pin:" \
      '  rust = ["1.xx.x", { version = "nightly-YYYY-MM-DD", components = "rust-src,llvm-tools" }]' \
      '  [env] FUZZ_TOOLCHAIN = "nightly-YYYY-MM-DD"'
    exit 1
  fi
  toolchains=$(rustup toolchain list 2> /dev/null) || toolchains=""
  if ! grep -q "^${FUZZ_TOOLCHAIN}" <<< "${toolchains}"; then
    org_finding "" "FUZZ_TOOLCHAIN='${FUZZ_TOOLCHAIN}' is declared but not installed" \
      "it rides the rust pin in mise.toml so it installs before tasks run, never mid-run"
    exit 1
  fi
  rust_surface "${FUZZ_TOOLCHAIN}"
  # RUSTUP_TOOLCHAIN as a per-command prefix: mise exports the stable
  # pin's value into the task env, and only a command-scoped assignment
  # beats it (the lint:msrv shape).
  #
  # The nightly's own directory (#1877): unset, cargo-llvm-cov falls back
  # to `target/llvm-cov-target`, where the stable leg's executables are,
  # and reports both. Named for the nightly's `rustc -vV` as the stable
  # leg's is for its own (coverage_run.py), so the two never meet.
  compiler=$(RUSTUP_TOOLCHAIN="${FUZZ_TOOLCHAIN}" "${ORG_PYTHON}" -I "${belt_dir}/../belt" gate-cache-key digest) || exit 1
  if [[ -z ${target_directory} ]]; then
    org_finding "" "cargo metadata named no target_directory — nowhere to measure Rust into"
    exit 1
  fi
  # shellcheck disable=SC2086  # ${excludes} is a built '--exclude <member>' list,
  # which cargo must receive as separate arguments
  report=$(CARGO_TARGET_DIR="${target_directory}/llvm-cov-target-${compiler}" \
    RUSTUP_TOOLCHAIN="${FUZZ_TOOLCHAIN}" \
    cargo llvm-cov --workspace --locked ${excludes} --branch --json --summary-only)
  # A count of 0 is refused, never floored: an uninstrumented run reports
  # `branches` as count 0, percent 0 (measured on stable 1.97.1 without
  # --branch), so a zero count is the shape of a run that measured no
  # branches rather than one that covered none.
  br_count=$(jq -r '.data[0].totals.branches.count // empty' <<< "${report}")
  br_pct=$(jq -r '.data[0].totals.branches.percent // empty' <<< "${report}")
  if [[ -z ${br_count} || -z ${br_pct} || ${br_count} == 0 ]]; then
    org_finding "" "the Rust report counted no branches (count '${br_count:-absent}') — a" \
      "measurement that reads nothing must not become a floor"
    exit 1
  fi
  echo "rust-branches ${br_pct}"
fi

# One coverage.py report, with its one failure the leg can name (#1528):
# a file recorded under a path no tracked file has. `relative_files`
# records a file relative to the directory its process ran in, so a
# test that starts a Python child from a subdirectory leaves a path the
# report cannot open, and coverage stops on a raw `No source for code`.
# The leg names the file, the cause and the remedy. The file is not
# dropped from the report: a measurement that silently loses a file
# would hold a floor over less than it says.
py_report() {
  local out missing
  if out=$("${py_venv}" -m coverage "$@" 2>&1); then
    [[ -z ${out} ]] || printf '%s\n' "${out}" >&2
    return 0
  fi
  missing=$(sed -n "s/^No source for code: '\([^']*\)'.*/\1/p" <<< "${out}" | sed -n 1p)
  if [[ -z ${missing} ]]; then
    printf '%s\n' "${out}" >&2
    exit 1
  fi
  org_finding "" "coverage recorded '${missing}', which no file in the tree matches —" \
    "a test ran a Python child under measurement from a directory other than the" \
    "repository root, and its files were recorded relative to that directory;" \
    "start the child from the repository root"
  exit 1
}

# The run's directory, where `measured` wrote what the suite measured.
run=${ORG_COVERAGE_RUN:-}

if [[ -n ${python_test} && ${legs} =~ ^(all|python)$ ]]; then
  # coverage.py's data from the repository's own `test` run (#1331,
  # #1667, #2177): the pytest run `measured` rewrote ran under coverage
  # and wrote here. The discovery roots stay where the repository wrote
  # them; the belt never restates them. coverage is read from the pytest
  # tool venv, asked of the belt's one check (tool_python.py).
  py_venv=$("${ORG_PYTHON}" -I "$(dirname "${BASH_SOURCE[0]}")/../belt" tool-python "${label}: python" pytest) || exit 1
  data=("${run:-/nonexistent}"/python/.coverage*)
  if [[ -z ${run} || ! -f ${run}/coverage.rc || ! -e ${data[0]} ]]; then
    # No figure, and the floor's record decides whether that is red
    # (#1666): its remedy names `measured`.
    echo "${label}: python: the test run measured no Python — its test command runs" >&2
    cat >&2 << 'REMEDY'
  pytest through "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}/belt" measured (#1667, #2177): `measured pytest …` or
  `measured python3 -m pytest …`; any other Python command is not measured,
  or no suite ran under mise
REMEDY
  else
    # The rc file `measured` wrote for this run: its data file, its
    # source, its branch and omit settings are the ones the suite ran
    # under.
    rc_file="${run}/coverage.rc"
    # --keep: the run's data stays for any other reader in the same run.
    if ! "${py_venv}" -m coverage combine --keep --rcfile="${rc_file}" --quiet >&2; then
      org_finding "" "the test task ran no measured Python — a measurement" \
        "that reads nothing must not become a floor"
      exit 1
    fi
    py_report json --rcfile="${rc_file}" --quiet -o "${out}/coverage.json"
    py_pct=$(jq -r '.totals.percent_statements_covered // empty' "${out}/coverage.json")
    br_pct=$(jq -r '.totals.percent_branches_covered // empty' "${out}/coverage.json")
    rm -f -- "${out}/coverage.json"
    if [[ -z ${py_pct} || -z ${br_pct} ]]; then
      org_finding "" "could not read a total from the Python report — a" \
        "measurement that reads nothing must not become a floor"
      exit 1
    fi
    # The report Codecov receives is rendered from this measurement's own
    # data, so the badge and the floor read one run (#707's law), and
    # the gate's run is the one the badge job uploads (#1528).
    py_report xml --rcfile="${rc_file}" --quiet -o "${out}/coverage.xml"
    echo "python ${py_pct}"
    echo "python-branches ${br_pct}"
  fi
fi

if [[ -n ${ts_test} && ${legs} =~ ^(all|typescript)$ ]]; then
  # The repository's own runner under its own coverage provider (#1357):
  # the vitest its test task runs through `measured`, the provider its
  # lockfile pins. The belt pins neither, and adds no second
  # instrumentation.
  provider=${ts_runner#vitest }
  case "${provider}" in
    none)
      org_finding "" "vitest runs the suite but the lockfile pins no coverage provider —" \
        "add @vitest/coverage-v8 to devDependencies at vitest's own version" \
        "(the belt pins no provider: the repository's lockfile owns it, #1357)"
      exit 1
      ;;
    both)
      org_finding "" "the lockfile pins both @vitest/coverage-v8 and @vitest/coverage-istanbul —" \
        "the leg does not choose between them; keep the one the suite uses"
      exit 1
      ;;
    *) ;;
  esac
  # The run `measured` made of the repository's own vitest (#2105):
  # its reports, in the run's directory. The leg runs nothing. No
  # report is no figure, and the floor's record decides whether that
  # is red (#1666).
  ts_dir="${run:-/nonexistent}/typescript"
  if [[ -z ${run} || ! -f ${ts_dir}/coverage-summary.json ]]; then
    echo "${label}: typescript: the test run measured no TypeScript —" >&2
    cat >&2 << 'REMEDY'
  name vitest on the measured command line: "measured pnpm exec vitest run"
REMEDY
  else
    ts_pct=$(jq -r '.total.lines.pct // empty' "${ts_dir}/coverage-summary.json" 2> /dev/null) || ts_pct=""
    ts_br=$(jq -r '.total.branches.pct // empty' "${ts_dir}/coverage-summary.json" 2> /dev/null) || ts_br=""
    # A total over nothing reads "Unknown", not a number.
    if [[ ! ${ts_pct} =~ ^[0-9.]+$ || ! ${ts_br} =~ ^[0-9.]+$ ]]; then
      org_finding "" "could not read a total from the vitest report — a" \
        "measurement that reads nothing must not become a floor"
      exit 1
    fi
    if [[ ! -f ${ts_dir}/lcov.info ]]; then
      org_finding "" "the vitest run wrote a summary and no lcov.info — the" \
        "upload is the measured run's own report"
      exit 1
    fi
    # The upload is this run's own lcov (#707's law). A name of its own:
    # lcov.info is the Rust leg's.
    cp "${ts_dir}/lcov.info" "${out}/lcov-typescript.info"
    echo "typescript ${ts_pct}"
    echo "typescript-branches ${ts_br}"
  fi
fi
if [[ -n ${run} && ${legs} =~ ^(all|plpgsql)$ && -d ${run}/plpgsql-coverage ]]; then
  # The reports the test run's teardowns wrote, one per database; the
  # merge, the reading and every refusal are plpgsql_coverage.py's. No
  # report is no plpgsql figure, and the floor's record decides whether
  # that is red.
  "${ORG_PYTHON}" -I "$(dirname "${BASH_SOURCE[0]}")/../belt" plpgsql-coverage \
    totals "${label}" "${run}/plpgsql-coverage" || exit 1
fi
org_done=1
