#!/usr/bin/env bash
# The Release PR's candidate build, postgres half (#2191): toolchain and
# package, no suite (CI gates tests; the derivation needs only the
# generated schema and the loadable library). Run by
# /pgrx/build-root.sh, which installs the headers at the image's own
# server first, for `belt generate-pgrx-upgrade`
# (belt/release/pgrx/generate_pgrx_upgrade.py).
set -euo pipefail
# The docker run line's environment.
: "${PG:?}"
: "${CRATE_DIR:?}"
: "${RUST_VERSION:?}"
: "${PGRX_VERSION:?}"
export HOME=/var/lib/postgresql
arch=$(uname -m)
curl --proto "=https" --tlsv1.2 -sSf -o /tmp/rustup-init \
  "https://static.rust-lang.org/rustup/dist/${arch}-unknown-linux-gnu/rustup-init"
chmod +x /tmp/rustup-init
/tmp/rustup-init -y --profile minimal \
  --default-toolchain "${RUST_VERSION}" --no-modify-path
# What rustup-init's env file does, without sourcing a file the linter
# cannot follow: cargo's bin directory first on PATH.
export PATH="${HOME}/.cargo/bin:${PATH}"
cargo install cargo-pgrx --version "${PGRX_VERSION}" --locked
cargo pgrx init "--pg${PG}" /usr/bin/pg_config
cd "/build/${CRATE_DIR}"
export CARGO_INCREMENTAL=0
cargo pgrx package \
  --no-default-features --features "pg${PG}" \
  --pg-config /usr/bin/pg_config \
  --out-dir /out/pkgroot
