#!/usr/bin/env bash
# Build, test and package inside the target Postgres: the
# pgrx-extension build step's docker run, moved out of the workflow
# when mounting the canon's writer of workflow commands grew the block
# past its ceiling (#1660, #1352).
#
# The canon's release/pgrx is mounted read-only at /pgrx and runs as
# plain scripts (#1380): build-root.sh installs the headers at the
# image's own server and sets the PostgreSQL floor (#1157, #1274), then
# becomes postgres for build.sh. The writer of findings is mounted
# beside them and named in ORG_FINDINGS_WRITER, the writer of workflow
# commands it sources beside it (#1934). The cargo-auditable binary mise
# installed from the caller's pin is mounted read-only on the
# container's PATH (#2710): `mise which`, never `command -v`, since a
# shim mounted into the container would not run, and where the tool is
# not installed mise ends the script in its own words. Source mounted
# read-only and copied inside: the container must not write into the
# checkout, and target/ never enters it.
#
# Run from the caller's checkout. Inputs: PG, RUST_VERSION,
# PGRX_VERSION, BUILD_IMAGE, UNTRUSTED_VERSION, UNTRUSTED_CRATE_DIR.
# Output: /tmp/out.
set -euo pipefail
: "${BUILD_IMAGE:?}"
: "${UNTRUSTED_VERSION:?}"
: "${UNTRUSTED_CRATE_DIR:?}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
writers="$(cd "${here}/../../mise" && pwd -P)"
epoch=$(git log -1 --pretty=%ct)
auditable=$(mise which cargo-auditable)
mkdir -p /tmp/out
docker run --rm \
  --env PG --env RUST_VERSION --env PGRX_VERSION \
  --env BUILD_IMAGE \
  --env VERSION="${UNTRUSTED_VERSION}" \
  --env CRATE_DIR="${UNTRUSTED_CRATE_DIR}" \
  --env SOURCE_DATE_EPOCH="${epoch}" \
  --volume "${PWD}:/src:ro" \
  --volume "${here}:/pgrx:ro" \
  --volume "${auditable}:/usr/local/bin/cargo-auditable:ro" \
  --volume "${writers}/findings.sh:/opt/org/findings.sh:ro" \
  --volume "${writers}/workflow-command.sh:/opt/org/workflow-command.sh:ro" \
  --volume "${writers}/tracked.sh:/opt/org/tracked.sh:ro" \
  --env ORG_FINDINGS_WRITER=/opt/org/findings.sh \
  --volume /tmp/out:/out \
  "${BUILD_IMAGE}" \
  bash /pgrx/build-root.sh /pgrx/build.sh
