"""The stand-in programs several release rows plant, one text each (#3250).

Each is a program's text; a row plants it through the `store` fixture
and says what it answers in the variables named here.
"""

# Any tool that is only called: it appends its name and its arguments,
# one a line and a blank line after, to ${STUB_LOG}, keeps its stdin as
# <name>.stdin beside the log, and exits 3 when ${STUB_FAIL} names it.
RECORDER = """#!/usr/bin/env bash
{ printf '%s\\n' "$(basename "$0")" "$@"; echo; } >> "${STUB_LOG}"
cat > "${STUB_LOG%/*}/$(basename "$0").stdin"
[[ ${STUB_FAIL-} != "$(basename "$0")" ]] || exit 3
"""

# A `cargo` asked only for its metadata: the document at ${STUB_METADATA}.
CARGO_METADATA = """#!/usr/bin/env bash
cat "${STUB_METADATA}"
"""

# A `cargo` asked for more than that: it appends its arguments, a line a
# call, to ${STUB_LOG}, and prints the file of ${STUB_CARGO} that its
# subcommand names.
CARGO_ANSWERS = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${STUB_LOG}"
cat "${STUB_CARGO}/$1"
"""

# A `stele release-plan`: it keeps its arguments, NUL-separated, in
# ${STUB_STELE_LOG}, and writes ${STUB_PLAN} to --out, or refuses as
# stele does when that is unset.
STELE_PLAN = """#!/usr/bin/env bash
printf '%s\\0' "$@" > "${STUB_STELE_LOG}"
out=""
while (($#)); do
  if [[ $1 == --out ]]; then out=$2; fi
  shift
done
if [[ -z ${STUB_PLAN:-} ]]; then
  echo "stele: refused: tag-taken: v1.1.0 already exists" >&2
  exit 1
fi
printf '%s' "${STUB_PLAN}" > "${out}"
"""

# A `gh` over one published release whose assets are the files of
# ${STUB_FIXTURES}. Every call is logged to ${GH_LOG}, one a line, its
# arguments NUL-separated. A view answers ${STUB_TAG}, or ${STUB_DRAFT},
# unless ${STUB_UNREADABLE} refuses the read of the draft's notes. The
# subcommand ${STUB_FAIL} names is refused with status 4.
GH_RELEASE = """#!/usr/bin/env bash
printf '%s\\0' "$@" >> "${GH_LOG}"
echo >> "${GH_LOG}"
if [[ "$1 $2" == "${STUB_FAIL-}" ]]; then
  echo "HTTP 404" >&2
  exit 4
fi
case "$1 $2" in
  "release view")
    case " $* " in
      *" tagName "*) echo "${STUB_TAG}" ;;
      *" isDraft,body "*)
        [[ -z ${STUB_UNREADABLE-} ]] || exit 1
        echo "{\\"isDraft\\":${STUB_DRAFT},\\"body\\":\\"\\"}"
        ;;
      *" isDraft "*) echo "${STUB_DRAFT}" ;;
      *" body "*) echo "" ;;
    esac
    ;;
  "release download")
    for asset in checksums.txt evidence-manifest.json; do
      [[ " $* " == *" ${asset} "* ]] || continue
      [[ -f ${STUB_FIXTURES}/${asset} ]] || {
        echo "release asset not found" >&2
        exit 1
      }
      cp "${STUB_FIXTURES}/${asset}" "${@: -1}"
    done
    ;;
  "release edit")
    for ((i = 1; i <= $#; i++)); do
      if [[ ${!i} == --notes-file ]]; then
        j=$((i + 1))
        cat -- "${!j}" > "${GH_LOG}.notes"
      fi
    done
    ;;
esac
"""

# A `gh` over one listing in the REST shape (`tag_name`, `draft`,
# `assets[].name`), ${STUB_LISTING}, so every call a version of the pgrx
# commands can make reads the same forge: the listing `gh api` streams,
# one release's assets, a download, which serves ${STUB_TARBALL}, and
# `gh release view` with no tag, which is the LATEST release
# (${STUB_LATEST}). Nothing asks for that last one now (#1592); it is
# answered so a row run against the code that did fails on what that code
# decided, not on a refused call. Each call is logged to ${GH_LOG}, and
# every one is refused with ${STUB_STATUS} where that is set.
#
# `gh api ... --paginate --jq` applies the filter to the COMBINED pages,
# not per page: measured against release-lab's 59 releases, where
# `--jq length` answers 59 rather than 30 then 29. So one jq over the
# whole listing is what the real call does, and a listing may span more
# than one page with no stub paginating.
GH_LISTING = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${GH_LOG}"
if [[ -n ${STUB_STATUS-} ]]; then
  echo "HTTP 502" >&2
  exit "${STUB_STATUS}"
fi
expr="."
tag=""
pattern=""
out=""
verb="$1 $2"
shift 2
while (($#)); do
  case "$1" in
    --jq) expr="$2"; shift ;;
    --pattern) pattern="$2"; shift ;;
    --output) out="$2"; shift ;;
    --repo | --json | -q) shift ;;
    -*) ;;
    *) tag="$1" ;;
  esac
  shift
done
case "${verb}" in
  api\\ *)
    jq -r "${expr}" "${STUB_LISTING}"
    ;;
  "release view")
    if [[ -z ${tag} ]]; then
      [[ -n ${STUB_LATEST} ]] || { echo "release not found" >&2; exit 1; }
      printf '%s\\n' "${STUB_LATEST}"
      exit 0
    fi
    one=$(jq --arg t "${tag}" 'first(.[] | select(.tag_name == $t))' "${STUB_LISTING}")
    [[ -n ${one} ]] || { echo "release not found" >&2; exit 1; }
    jq -r "${expr}" <<< "${one}"
    ;;
  "release download")
    hits=$(jq --arg t "${tag}" --arg p "${pattern}" \\
      '[.[] | select(.tag_name == $t) | .assets[].name | select(. == $p)] | length' \\
      "${STUB_LISTING}")
    [[ ${hits} != 0 && -n ${STUB_TARBALL} ]] || { echo "no assets match" >&2; exit 1; }
    cp "${STUB_TARBALL}" "${out}"
    ;;
esac
"""
