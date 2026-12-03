#!/usr/bin/env bash
# Type-check a repository's tracked Python with mypy at its strictest.
# Org canon — the body of `lint:python-types` (#1604), collected by
# `ci`. The label it prints is its one argument.
#
# The config is the belt's (mise/mypy.ini), passed with --config-file,
# which replaces discovery: a repository's own mypy config is not read.
# Three things mypy itself lets through are red here, each measured on
# mypy 2.4.1 (docs/tooling-verdicts.md):
#   - the delivered config missing (mypy would refuse, exit 2, but the
#     message would not say the belt did not arrive);
#   - a line mypy prints about the config file: an unknown key or an
#     unparsable file is a warning and exit 0 under mypy's defaults;
#   - a seam in a source file that lowers the org's level for itself
#     (inline `# mypy:`, any `# type: ignore`, `no_type_check`),
#     named by python_types_seams.py.
# A mypy that is not the belt's pin is red by name: a stale install
# would check against another version's rules.
#
# mypy is run once per environment the code runs in (#2229), each run
# resolving imports and the Python version from that environment's
# interpreter: a test, a property, a `conftest.py`, a file beside one
# and a `testing` package on the pytest tool venv's (pytest and
# Hypothesis resolve there), everything else on `python3`, the belt's
# pin, where a command runs with nothing installed. The split is read
# from each file's path (python_populations.py). A population with no
# file is not run; with no pytest installed, every file is on
# `python3`. The venv is asserted to sit on the belt's pin.
set -euo pipefail

# The writer beside this file, found with no command run (#1934).
org__here=${BASH_SOURCE[0]%/*}
[[ ${org__here} != "${BASH_SOURCE[0]}" ]] || org__here=.
# shellcheck source=mise/findings.sh
. "${org__here}/findings.sh"
unset org__here
: "${ORG_PYTHON:?unset — the belt Python (CI: the canon action; local: the belt [env])}"
belt="${ORG_BELT_DIR:?unset — no belt (CI: MISE_GLOBAL_CONFIG_FILE; local: lefthook run post-checkout)}"
label="${1:?expected the task name}"
# The task this script reports for, where mise named none (#1934).
org_task "${label}"

args=() && org_tracked_read args ':!vendor/**' '*.py' '*.pyi'
[[ -n ${args[0]+set} ]] || {
  echo "${label}: no Python tracked, skipped"
  exit 0
}

cfg="${belt}/mypy.ini"
[[ -r ${cfg} ]] || {
  org_finding "" "${cfg} is missing — the belt did not arrive"
  exit 1
}
command -v mypy > /dev/null || {
  org_finding "" "Python tracked but mypy is missing — the belt pins pipx:mypy; run: mise install"
  exit 1
}
pinned=$(awk -F'"' '/^"pipx:mypy" = "/ { print $4 }' "${belt}/config.toml")
running=$(mypy --version | awk '{ print $2 }')
[[ -n ${pinned} && ${running} == "${pinned}" ]] || {
  org_finding "" "mypy ${running:-unknown} is running but the belt pins '${pinned:-nothing}'" \
    "reinstall: mise install -f pipx:mypy"
  exit 1
}

# Fill the named array with one population's files, read NUL-safely
# from a file so the command's status is the function's.
population() {
  local into=$1 list i=0
  shift
  list=$(mktemp) || return 1
  if ! "${ORG_PYTHON}" -I "${belt%/*}/belt" python-populations "$@" > "${list}"; then
    rm -- "${list}"
    return 1
  fi
  while IFS= read -r -d '' "${into}[i]"; do i=$((i + 1)); done < "${list}"
  # The read that met the end set one more, empty, element.
  unset "${into}[i]"
  rm -- "${list}"
}

# The venv's files go to the pytest venv's interpreter, which the
# belt's one check asks sits on the belt's Python (#1788); the rest go
# to `python3`. With no pytest, there is one population.
python3_exe=$(command -v python3)
venv_exe=""
venv=()
rest=("${args[@]}")
if command -v pytest > /dev/null; then
  venv_exe=$("${ORG_PYTHON}" -I "${belt%/*}/belt" tool-python "${label}" pytest) || exit 1
  population venv venv "${args[@]}" || exit 1
  rest=() && population rest python3 "${args[@]}" || exit 1
fi

red=0
seams=$("${ORG_PYTHON}" -I "${belt%/*}/belt" python-types-seams "${args[@]}") || red=1
if [[ -n ${seams} ]]; then
  detail=()
  while IFS= read -r line; do detail+=("${line}"); done <<< "${seams}"
  org_finding "" "these lower the org's level for their own file:" \
    "${detail[@]}"
fi

# The import roots, derived from the tracked files (python_roots.py,
# #1634): mypy follows neither a script's own directory nor the sibling
# root a file names from its `__file__`, so it is handed both, and the
# tree the belt package sits in, where a property file's `from
# belt.testing.typed_hypothesis import given` resolves as the
# properties runner resolves it (#1604, #2177). Both runs read the same
# roots.
# Two files that would be one module are red by name, before mypy stops.
roots=$("${ORG_PYTHON}" -I "${belt%/*}/belt" python-roots "${belt%/*}" "${args[@]}") || {
  org_finding "" "rename one of each pair above so every module name is one file's"
  exit 1
}

# One mypy run on one interpreter: its findings printed, red when it is.
check() {
  local exe=$1 status=0 out
  shift
  out=$(MYPYPATH="${roots}" mypy --config-file "${cfg}" --python-executable "${exe}" "$@" 2>&1) || status=$?
  [[ -z ${out} ]] || printf '%s\n' "${out}"
  if grep -qF "${cfg}:" <<< "${out}"; then
    org_finding "" "mypy did not load ${cfg} cleanly (above) — its defaults would be in force"
    red=1
  fi
  if ((status != 0)); then
    org_finding "" "mypy exited ${status}; findings above, fixed in the code, never by lowering a level"
    red=1
  fi
}

[[ -z ${rest[0]+set} ]] || check "${python3_exe}" "${rest[@]}"
[[ -z ${venv[0]+set} ]] || check "${venv_exe}" "${venv[@]}"
((red == 0)) || exit 1
echo "${label}: ${#args[@]} file(s) clean under mypy ${running}"
