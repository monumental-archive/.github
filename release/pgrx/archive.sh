#!/usr/bin/env bash
# Pack one cell's two release archives, normalised so that the same
# trees give the same bytes (#118): the installable tree in one and its
# split debug info in the other (#1274), each with the notices of what
# the library was compiled from beside it (#3448). A tree that is
# missing fails tar, and so the release.
#
# The notices are a tree of their own because the container's postgres
# user owns OUT, so nothing on the runner can write there.
#
#   archive.sh OUT NOTICES BASE
#
#   OUT      holds pkgroot/ and debugroot/, as the container left them
#   NOTICES  holds LICENSES/ and THIRD-PARTY-LICENSES/; absolute, since
#            tar reads it from OUT
#   BASE     the archives' path, up to .tar.gz and -debug.tar.gz
#
# Input: SOURCE_DATE_EPOCH, every member's time.
set -euo pipefail
: "${SOURCE_DATE_EPOCH:?}"
out=$1
notices=$2
base=$3
pack() {
  tar --sort=name --owner=0 --group=0 --numeric-owner \
    --mtime="@${SOURCE_DATE_EPOCH}" -cf - \
    -C "${out}" "$1" -C "${notices}" LICENSES THIRD-PARTY-LICENSES \
    | gzip -n > "$2"
}
pack pkgroot "${base}.tar.gz"
pack debugroot "${base}-debug.tar.gz"
