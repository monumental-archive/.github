#!/usr/bin/env bash
# Pack one cell's two release archives, normalised so that the same
# trees give the same bytes (#118): the installable tree in one and its
# split debug info in the other (#1274), each with the notices of what
# the library was compiled from beside it (#3448). A tree that is
# missing fails the copy or tar, and so the release.
#
# The notices come from two places: the runner's, of the crates, and the
# container's, of PostgreSQL. The container's postgres user owns OUT, so
# nothing on the runner can write there, and the two are laid into one
# tree here: one THIRD-PARTY-LICENSES/ in each archive, in name order.
#
#   archive.sh OUT NOTICES BASE
#
#   OUT      holds pkgroot/, debugroot/ and notices/, as the container
#            left them
#   NOTICES  holds LICENSES/ and THIRD-PARTY-LICENSES/
#   BASE     the archives' path, up to .tar.gz and -debug.tar.gz
#
# Inputs: SOURCE_DATE_EPOCH, every member's time, and PG.
set -euo pipefail
: "${SOURCE_DATE_EPOCH:?}"
: "${PG:?}"
# The canon's writer of findings (#1934), in this tree, found with no
# command run.
org__here=${BASH_SOURCE[0]%/*}
[[ ${org__here} != "${BASH_SOURCE[0]}" ]] || org__here=.
# shellcheck source=mise/findings.sh
. "${org__here}/../../mise/findings.sh"
unset org__here
out=$1
notices=$2
base=$3
server=("${out}"/notices/THIRD-PARTY-LICENSES/postgresql@*/copyright)
if [[ ! -f ${server[0]} ]]; then
  msg="${out}/notices holds no THIRD-PARTY-LICENSES/postgresql@<version>/copyright,"
  msg+=" the notice of postgresql-server-dev-${PG}"
  org_finding_annotated "" "${msg}"
  exit 1
fi
stage=$(mktemp -d)
cp -R "${notices}/." "${out}/notices/." "${stage}"
pack() {
  tar --sort=name --owner=0 --group=0 --numeric-owner \
    --mtime="@${SOURCE_DATE_EPOCH}" -cf - \
    -C "${out}" "$1" -C "${stage}" LICENSES THIRD-PARTY-LICENSES \
    | gzip -n > "$2"
}
pack pkgroot "${base}.tar.gz"
pack debugroot "${base}-debug.tar.gz"
rm -r "${stage}"
