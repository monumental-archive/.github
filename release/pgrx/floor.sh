#!/usr/bin/env bash
# What the release needs of a server, stated where a person meets the
# failure. Every script that installs or updates TO this release,
# <ext>--<version>.sql and each <ext>--*--<version>.sql, begins with
# floor.sql.in, filled: one DO block that asks two things.
#
# The database's encoding is UTF8, or the script ends in an ERROR
# (#3959). pgrx hands a function its text as a Rust &str, and raises on
# the first that is not ASCII in any other encoding, so the failure is
# certain and would come later, in a query.
#
# The server is no older than the build's: the PostgreSQL floor (#1274).
# A library built against a newer minor can need a server symbol an
# older minor lacks (18.7 added heap_datum_check; edtf 1.3.4's pg18
# library fails on 18.6 with `undefined symbol`), and the explanation
# prints in the same output as the failure. A WARNING, never an error:
# most minors do not move the floor.
#
# The block's dollar-quote tag must be one no generated script uses
# (#1380).
#
#   floor.sh EXTDIR VERSION FLOOR_XY FLOOR_NUM
set -euo pipefail
# The canon's writer of findings (#1934), which brings its one writer of
# workflow commands (#1660): the copy the container run mounts and
# names, beside its writer of workflow commands, or this tree's own on
# the runner, found with no command run.
org__here=${BASH_SOURCE[0]%/*}
[[ ${org__here} != "${BASH_SOURCE[0]}" ]] || org__here=.
# shellcheck source=mise/findings.sh
. "${ORG_FINDINGS_WRITER:-${org__here}/../../mise/findings.sh}"
unset org__here
extdir=$1
version=$2
xy=$3
num=$4
template=$(cat "${BASH_SOURCE[0]%/*}/floor.sql.in")
for control in "${extdir}"/*.control; do
  ext=$(basename "${control}" .control)
  block="${template//@NUM@/${num}}"
  block="${block//@XY@/${xy}}"
  block="${block//@EXT@/${ext}}"
  block="${block//@VERSION@/${version}}"
  shopt -s nullglob
  scripts=("${extdir}/${ext}--${version}.sql" "${extdir}/${ext}--"*"--${version}.sql")
  shopt -u nullglob
  for script in "${scripts[@]}"; do
    [[ -f ${script} ]] || continue
    if grep -qF "pgrx_floor" "${script}"; then
      org_finding_annotated "" "${script##*/} already uses the pgrx_floor tag"
      exit 1
    fi
    {
      printf "%s\n\n" "${block}"
      cat "${script}"
    } > "${script}.floor"
    mv "${script}.floor" "${script}"
  done
  org_notice "${ext} ${version} was built against PostgreSQL ${xy}"
done
