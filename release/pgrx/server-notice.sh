#!/usr/bin/env bash
# Copy PostgreSQL's own notice out of the build container (#3448). pgrx
# compiles wrappers of the server headers' inline functions into every
# extension, and PostgreSQL is no crate, so cargo's graph, which names
# the rest of what is compiled in, cannot name it. The headers' own
# Debian package holds the notice, and it is carried whole. An image may
# be set to leave documentation out at install, so the file is looked
# for, never presumed.
#
#   server-notice.sh VERSION DOC NOTICES
#
#   VERSION  the server's, and so its headers' package's
#   DOC      where packages put their documentation: /usr/share/doc
#   NOTICES  the tree that THIRD-PARTY-LICENSES/ is made in
#
# Input: PG, the major.
set -euo pipefail
: "${PG:?}"
# The canon's writer of findings (#1934), which brings its one writer of
# workflow commands (#1660): the copy the container run mounts and
# names, beside its writer of workflow commands, or this tree's own on
# the runner, found with no command run.
org__here=${BASH_SOURCE[0]%/*}
[[ ${org__here} != "${BASH_SOURCE[0]}" ]] || org__here=.
# shellcheck source=mise/findings.sh
. "${ORG_FINDINGS_WRITER:-${org__here}/../../mise/findings.sh}"
unset org__here
version=$1
package=postgresql-server-dev-${PG}
notice=$2/${package}/copyright
into=$3/THIRD-PARTY-LICENSES/postgresql@${version}
if [[ ! -f ${notice} ]]; then
  msg="${package} ${version} left no ${notice}; the extension compiles"
  msg+=" PostgreSQL's header code in and carries its notice from there"
  org_finding_annotated "" "${msg}"
  exit 1
fi
mkdir -p "${into}"
cp "${notice}" "${into}/copyright"
chmod 0644 "${into}/copyright"
