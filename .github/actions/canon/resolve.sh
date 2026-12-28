#!/usr/bin/env bash
# Name the canon tree this run resolved, and its ref.
#
# The canon action's first step (#1386). It ships beside action.yml and
# runs from the action's own path, because it is the step that makes
# the canon tree available: it cannot be a canon helper under mise/ or
# release/, and it stays shell because it runs before any tool is
# installed and must depend on nothing the runner does not carry (bash
# and coreutils, and on Windows Git Bash's own cygpath).
#
# The tree is the one `$/.github/actions/canon` was resolved from: this
# script's own directory, three levels down from the tree's root. The
# canon's repository is CANON_REPOSITORY, which action.yml passes in, so
# no organisation name is written here.
#
# Inputs: CANON_REPOSITORY, GITHUB_REPOSITORY, GITHUB_SHA,
# GITHUB_OUTPUT, RUNNER_OS. Outputs: `ref`, the canon ref this run
# resolved, and `path`, the tree's absolute path, in a form every
# program on the runner reads.
set -euo pipefail
: "${CANON_REPOSITORY:?CANON_REPOSITORY must be set (action.yml passes the canon repository)}"
: "${GITHUB_REPOSITORY:?}"
: "${GITHUB_SHA:?}"
: "${GITHUB_OUTPUT:?}"
: "${RUNNER_OS:?}"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
# Git Bash's pwd names D:\a as /d/a, which its own programs alone read.
# --mixed gives D:/a: Windows' own form, with the forward slashes the
# match on _actions below reads (#3573).
if [[ ${RUNNER_OS} == Windows ]]; then
  root="$(cygpath --mixed "${root}")"
fi
# A tree without the belt is refused before anything is read from it,
# so its one command is a literal and the path follows on a plain line.
if [[ ! -f "${root}/mise/include/base.toml" || ! -f "${root}/mise/findings.sh" ]]; then
  echo "::error::the resolved canon tree has no mise/include/base.toml or mise/findings.sh — not a canon tree"
  printf '  resolved: %q\n' "${root}"
  exit 1
fi
# The canon's finding writer (#1890, #1934), in this tree: it reports
# through the one writer of workflow commands (#1660) beside it. No task
# runs this script, so a finding names the script's own file name.
# shellcheck source=mise/findings.sh
. "${root}/mise/findings.sh"
case "${root}" in
  */_actions/"${CANON_REPOSITORY}"/*)
    # Remote resolution: the path segment under _actions is the ref the
    # caller pinned, verbatim.
    ref="$(basename "${root}")"
    ;;
  *)
    # Local resolution: the canon running itself, where the tree is the
    # running commit by definition. Anything else here is a resolution
    # shape this action does not understand — refuse rather than guess.
    if [[ ${GITHUB_REPOSITORY} != "${CANON_REPOSITORY}" ]]; then
      emsg="canon action resolved to '${root}' in ${GITHUB_REPOSITORY} — not an _actions path and not a canon"
      emsg+=" self-call"
      org_finding_annotated "" "${emsg}"
      exit 1
    fi
    ref="${GITHUB_SHA}"
    ;;
esac
org_say "canon resolved: ${ref} at ${root}"
{
  echo "ref=${ref}"
  echo "path=${root}"
} >> "${GITHUB_OUTPUT}"
