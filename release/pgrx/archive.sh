#!/usr/bin/env bash
# Pack one cell's two release archives, normalised so that the same
# trees give the same bytes (#118): the installable tree and, beside it,
# the notices of what its library was compiled from (#3448); and the
# split debug info on its own (#1274). The debug archive holds no
# compiled code, so it carries no notices. A tree that is missing fails
# tar, and so the release.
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
pack=(tar --sort=name --owner=0 --group=0 --numeric-owner
  --mtime="@${SOURCE_DATE_EPOCH}" -C "${out}" -cf -)
"${pack[@]}" pkgroot -C "${notices}" LICENSES THIRD-PARTY-LICENSES \
  | gzip -n > "${base}.tar.gz"
"${pack[@]}" debugroot | gzip -n > "${base}-debug.tar.gz"
