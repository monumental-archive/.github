#!/usr/bin/env bash
# A repository's Python properties, under the belt's Hypothesis profile.
# Org canon — the body of `test:python-properties` (the gate, `gate`)
# and `audit:python-properties` (the Monday audit, `audit`), one script
# so the two tasks find the same files the same way (#1332).
#
# The subject is every tracked `prop_*.py`. Those files sit beside the
# `test_*.py` suites they extend and are pytest tests using `@given`
# (#2177); a repository's own `test` task never collects them, so its
# ordinary suites run without Hypothesis. The gate half also holds that
# line: a tracked Python file that is not a property file and imports
# Hypothesis is red by name.
#
# ORG_SHARD=k/n passes through to the runner, which takes that shard
# of the files listed here (#1631, #2160): the audit runs eight legs,
# and a repository's shards.toml may shard the gate's.
#
# THE INTERPRETER IS THE PYTEST TOOL VENV'S, asserted to be the belt's
# pin. The properties import the repository's own helpers, which the
# gate's `test` runs on `python3`; a venv uv built on an interpreter
# of its own (the hidden-Python trap the belt's UV_* env exists for)
# would test them on a different Python, silently.
set -euo pipefail

# The writer beside this file, found with no command run (#1934).
org__here=${BASH_SOURCE[0]%/*}
[[ ${org__here} != "${BASH_SOURCE[0]}" ]] || org__here=.
# shellcheck source=mise/findings.sh
. "${org__here}/findings.sh"
unset org__here
: "${ORG_PYTHON:?unset — the belt Python (CI: the canon action; local: the belt [env])}"

profile="${1:-}"
case "${profile}" in
  gate) label="test:python-properties" ;;
  audit) label="audit:python-properties" ;;
  *)
    org_finding "" "expected gate or audit, got '${profile}'"
    exit 2
    ;;
esac
# The task this script reports for, where mise named none (#1934).
org_task "${label}"
: "${ORG_CANON_DIR:?unset — no belt (CI: MISE_GLOBAL_CONFIG_FILE; local: lefthook run post-checkout)}"

# git's default pathspec lets `*` cross a slash, so this lists every
# `prop_*.py` at any depth; the loop keeps the ones whose NAME starts
# prop_.
listed=() && org_tracked_read listed ':!vendor/**' '*prop_*.py'
args=()
for f in ${listed[@]+"${listed[@]}"}; do
  [[ ${f##*/} != prop_*.py ]] || args+=("${f}")
done
[[ -n ${args[0]+set} ]] || {
  echo "${label}: no prop_*.py tracked, skipped"
  exit 0
}

if [[ ${profile} == gate ]]; then
  # The design condition, enforced: ordinary tests never import
  # Hypothesis. Read from each file's syntax tree, so a fixture that
  # carries Hypothesis source as a string is not an importer. The
  # belt's own runner and its typed `given` are the two other files
  # that may.
  python=() && org_tracked_read python ':!vendor/**' '*.py'
  ordinary=()
  for f in ${python[@]+"${python[@]}"}; do
    case ${f} in
      */prop_*.py | prop_*.py | belt/testing/property_profiles.py | belt/testing/typed_hypothesis.py) ;;
      *) ordinary+=("${f}") ;;
    esac
  done
  leaks=""
  if [[ -n ${ordinary[0]+set} ]]; then
    leaks=$(printf '%s\0' "${ordinary[@]}" \
      | xargs -0 "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}/belt" hypothesis-imports)
  fi
  if [[ -n ${leaks} ]]; then
    detail=()
    while IFS= read -r leak; do detail+=("${leak}"); done <<< "${leaks}"
    org_finding "" "these import Hypothesis (or cannot be read) but are not prop_*.py files:" \
      "${detail[@]}" \
      "property tests live in prop_*.py, so the ordinary suites run with nothing installed"
    exit 1
  fi
  # A property takes the belt's typed `given` (#1604): Hypothesis's own
  # is typed `Callable[..., None]`, which the belt's mypy reds on every
  # property, and the typed one also refuses a strategy that does not
  # match its parameter.
  untyped=$(printf '%s\0' "${args[@]}" \
    | xargs -0 "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}/belt" hypothesis-imports --given)
  if [[ -n ${untyped} ]]; then
    detail=()
    while IFS= read -r file; do detail+=("${file}"); done <<< "${untyped}"
    org_finding "" "these take given from hypothesis, not the belt's typed one:" \
      "${detail[@]}" \
      "write: from belt.testing.typed_hypothesis import given"
    exit 1
  fi
fi

# The venv must sit on the belt's Python, and import Hypothesis: the
# belt's one check asks both (tool_python.py, #1788). The first call
# names the interpreter the properties run on; the second, with
# `--site`, has that venv import the package, and its directory is not
# needed here. The runner is the belt's command, on that interpreter.
venv_python=$("${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}/belt" \
  tool-python "${label}" pytest) || exit 1
"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}/belt" \
  tool-python "${label}" pytest --site hypothesis > /dev/null || exit 1

"${venv_python}" -I "${ORG_CANON_DIR:?}/belt" python-properties "${profile}" "${args[@]}"
