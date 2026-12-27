"""coverage_go_rust's helpers, shared by both suites (#2706).

tests/unit/test_coverage_go_rust.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

# The Rust leg's tools: rustup asserting llvm-tools, and cargo answering
# the workspace read (no pgrx crate) and the measurement.
RUSTUP = """\
#!/usr/bin/env bash
echo "llvm-tools-stub"
"""
# A stand-in cargo, enough to follow the Rust leg (#1653). It logs each
# call to STUB_DIR/cargo.log; answers `metadata` with the planted tree as
# workspace root and target (STUB_METADATA, a file, replaces the
# packages, `<root>` read as the root); `llvm-cov show-env` as
# cargo-llvm-cov 0.9.1 does, the profile path under the CARGO_TARGET_DIR
# it is given; `nextest run` and `test` write one profile there when
# instrumented, or fail with STUB_CARGO_FAIL; and `llvm-cov report`
# writes lcov for each `file:found:hit` in STUB_FILES whose name no
# `--ignore-filename-regex` matches, as the real report leaves such a
# file out: its path from the workspace root under `--remap-path-prefix`,
# its absolute path without (#3372).
CARGO = """\
#!/usr/bin/env bash
echo "$*" >> "${STUB_DIR}/cargo.log"
out=""
root="${PWD}/"
ignore=()
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
  case "${args[i]}" in
    --output-path) out=${args[i + 1]} ;;
    --remap-path-prefix) root="" ;;
    --ignore-filename-regex) ignore+=("${args[i + 1]}") ;;
    *) ;;
  esac
done
case "$1 ${2:-}" in
  "metadata --no-deps")
    packages='{"packages": [], "workspace_members": []}'
    if [[ -n ${STUB_METADATA:-} ]]; then
      packages=$(sed "s|<root>|${PWD}|g" "${STUB_METADATA}")
    fi
    jq -c --arg root "${PWD}" \\
      '. + {target_directory: ($root + "/target"), workspace_root: $root}' \\
      <<< "${packages}"
    ;;
  "llvm-cov show-env")
    echo "export LLVM_PROFILE_FILE='${CARGO_TARGET_DIR}/tree-%p-%8m.profraw'"
    echo "export RUSTC_WRAPPER=/stub/cargo-llvm-cov"
    echo "export CARGO_LLVM_COV_TARGET_DIR='${CARGO_TARGET_DIR}'"
    ;;
  "llvm-cov clean") rm -f "${CARGO_TARGET_DIR}"/*.profraw ;;
  "llvm-cov report")
    : > "${out}"
    for record in ${STUB_FILES}; do
      IFS=: read -r file found hit <<< "${record}"
      for one in ${ignore[@]+"${ignore[@]}"}; do
        [[ ! ${root}${file} =~ ${one} ]] || continue 2
      done
      printf 'SF:%s\\nLF:%s\\nLH:%s\\nend_of_record\\n' \\
        "${root}${file}" "${found}" "${hit}" >> "${out}"
    done
    ;;
  "nextest run" | "test "*)
    [[ -z ${STUB_CARGO_FAIL:-} ]] || exit 101
    if [[ -n ${LLVM_PROFILE_FILE:-} ]]; then
      mkdir -p "$(dirname "${LLVM_PROFILE_FILE}")"
      : > "$(dirname "${LLVM_PROFILE_FILE}")/tree-$$-1.profraw"
    fi
    ;;
  *) exit 1 ;;
esac
"""
