#!/usr/bin/env bash
# The Release PR's round-trip proof (#132, #1324, #2191), for `belt
# generate-pgrx-upgrade` (belt/release/pgrx/generate_pgrx_upgrade.py):
# the exact consumer sequence, then catalog equality. As root inside the
# build image, the previous release's real package is installed and a
# cluster creates the extension at the old version; the candidate
# package lands over it with the derived script under proof, and the
# upgraded database must equal one with a fresh install of the
# candidate, by PostgreSQL's whole account of each (#3809): the
# extension's own record, its members, and pg_dump's schema. The cluster
# work runs as postgres, in this same file's phases.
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
    # pg_dump writes a random \restrict key into a dump, on the minors
    # that let the caller fix it.
    dump=(pg_dump --schema-only)
    usage=$(pg_dump --help)
    if [[ ${usage} == *--restrict-key* ]]; then
      dump+=(--restrict-key=proof)
    fi
    # The record is the extension's whole row but its own OID, each OID
    # in it as the name it stands for, a configuration table beside its
    # condition.
    row="FROM pg_extension AS e WHERE e.extname = '${NAME}'"
    record="SELECT jsonb_pretty(
        to_jsonb(e) - 'oid' - 'extcondition' || jsonb_build_object(
          'extowner', e.extowner::regrole,
          'extnamespace', e.extnamespace::regnamespace,
          'extconfig', (
            SELECT jsonb_object_agg(c.config::regclass::text, c.condition)
            FROM unnest(e.extconfig, e.extcondition) AS c (config, condition)
          )
        )
      ) ${row};"
    tied="FROM pg_depend WHERE deptype = 'e'
      AND refclassid = 'pg_extension'::regclass
      AND refobjid = (SELECT e.oid ${row})"
    members="SELECT pg_identify_object(classid, objid, objsubid) ${tied} ORDER BY 1;"
    # pg_dump passes over an extension's members, and over the privileges
    # an extension's script set. Both databases are thrown away, so in
    # each the rows that say so are deleted, and it writes them all.
    detach="WITH privileges AS (
        DELETE FROM pg_init_privs WHERE privtype = 'e'
      ), detached AS (
        DELETE ${tied} RETURNING 1
      ) SELECT count(*) FROM detached;"
    for db in upgraded fresh; do
      psql -v ON_ERROR_STOP=1 -d "${db}" -tA -c "${record}" -c "${members}" \
        > "/tmp/${db}.account"
      count=$(psql -v ON_ERROR_STOP=1 -d "${db}" -tA -c "${detach}")
      # An extension has at least one member, so none is a proof that
      # read nothing (#1324).
      if [[ ${count} == 0 ]]; then
        msg="the ${db} database has no member of ${NAME} — the proof read nothing"
        org_finding_annotated "" "${msg}"
        exit 1
      fi
      "${dump[@]}" "${db}" >> "/tmp/${db}.account"
    done
    if ! diff -u /tmp/upgraded.account /tmp/fresh.account; then
      msg="upgraded ${NAME} catalog differs from a fresh ${NEW} install — the"
      msg+=" derived script is unsound; see the diff above"
      org_finding_annotated "" "${msg}"
      exit 1
    fi
    echo "proof: ${NAME} ${PREV} -> ${NEW} upgraded catalog identical to fresh install (${count} members)"
    ;;
  *)
    org_finding_annotated "" "unknown phase '$1' (create or compare)"
    exit 2
    ;;
esac
