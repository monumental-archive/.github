#!/usr/bin/env bash
# The Release PR's round-trip proof (#132, #1324, #2191), for `belt
# generate-pgrx-upgrade` (belt/release/pgrx/generate_pgrx_upgrade.py):
# the exact consumer sequence, then catalog equality. As root inside the
# build image, the previous release's real package is installed and a
# cluster creates the extension at the old version; the candidate
# package lands over it with the derived script under proof, and the
# upgraded catalog must equal a fresh install of the candidate,
# compared through release/pgrx/upgrade-snapshot.sql. The cluster work
# runs as postgres, in this same file's phases.
#
#   upgrade-proof.sh            as root: the whole sequence
#   upgrade-proof.sh create     as postgres: a cluster with NAME at PREV
#   upgrade-proof.sh compare    as postgres: UPDATE to NEW, compare
#
# Environment: PG, NAME, PREV, NEW. The previous package root is mounted
# at /prev, the candidate's at /new, the derived script at
# /work/upgrade.sql.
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
: "${PG:?}"
: "${NAME:?}"
: "${PREV:?}"
: "${NEW:?}"
snapshot=/pgrx/upgrade-snapshot.sql
keep=PG,NAME,PREV,NEW,MISE_TASK_NAME,ORG_FINDINGS_WRITER
case ${1:-root} in
  root)
    lib="/usr/lib/postgresql/${PG}/lib"
    ext="/usr/share/postgresql/${PG}/extension"
    cp -a "/prev${lib}/." "${lib}/"
    cp -a "/prev${ext}/." "${ext}/"
    su -w "${keep}" postgres -s /bin/bash "$0" create
    # The candidate package lands over the old — exactly what a package
    # upgrade does — together with the derived script under proof.
    cp -a "/new${lib}/." "${lib}/"
    cp -a "/new${ext}/." "${ext}/"
    cp /work/upgrade.sql "${ext}/${NAME}--${PREV}--${NEW}.sql"
    su -w "${keep}" postgres -s /bin/bash "$0" compare
    ;;
  create)
    bin="/usr/lib/postgresql/${PG}/bin"
    "${bin}/initdb" -D /tmp/pgdata -A trust > /dev/null
    "${bin}/pg_ctl" -D /tmp/pgdata -o "-c listen_addresses=" -w start > /dev/null
    createdb upgraded
    psql -v ON_ERROR_STOP=1 -d upgraded \
      -c "CREATE EXTENSION ${NAME} VERSION '${PREV}';" > /dev/null
    ;;
  compare)
    psql -v ON_ERROR_STOP=1 -d upgraded \
      -c "ALTER EXTENSION ${NAME} UPDATE TO '${NEW}';" > /dev/null
    got=$(psql -v ON_ERROR_STOP=1 -d upgraded -tA \
      -c "SELECT extversion FROM pg_extension WHERE extname = '${NAME}';")
    if [[ ${got} != "${NEW}" ]]; then
      org_finding_annotated "" "upgrade left extversion ${got}, wanted ${NEW}"
      exit 1
    fi
    createdb fresh
    psql -v ON_ERROR_STOP=1 -d fresh \
      -c "CREATE EXTENSION ${NAME} VERSION '${NEW}';" > /dev/null
    # ON_ERROR_STOP: without it psql exits 0 on an SQL error, the
    # snapshot is empty, and two empty files compare equal (#1324). An
    # extension has at least one member object, so an empty snapshot
    # read nothing.
    for db in upgraded fresh; do
      psql -v ON_ERROR_STOP=1 -d "${db}" -tA -v ext="${NAME}" -f "${snapshot}" \
        > "/tmp/${db}.snap"
      if [[ ! -s /tmp/${db}.snap ]]; then
        msg="${db} catalog snapshot of ${NAME} is empty — the proof read nothing"
        org_finding_annotated "" "${msg}"
        exit 1
      fi
    done
    if ! diff -u /tmp/upgraded.snap /tmp/fresh.snap; then
      msg="upgraded ${NAME} catalog differs from a fresh ${NEW} install — the"
      msg+=" derived script is unsound; see the diff above"
      org_finding_annotated "" "${msg}"
      exit 1
    fi
    # Rows, not lines: a function definition spans several lines.
    query=$(< "${snapshot}")
    objects=$(psql -v ON_ERROR_STOP=1 -d fresh -tA -v ext="${NAME}" \
      <<< "SELECT count(*) FROM (${query}) AS snapshot;")
    echo "proof: ${NAME} ${PREV} -> ${NEW} upgraded catalog identical to fresh install (${objects} objects)"
    ;;
  *)
    org_finding_annotated "" "unknown phase '$1' (create or compare)"
    exit 2
    ;;
esac
