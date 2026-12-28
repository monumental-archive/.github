"""A stubbed forge for the proposers' rows (#1897, #2728).

`gh` first on PATH answers every call a proposal makes and records
each one, so a row asserts exactly what was written. `Forge` lays out
the stub, its state and an empty artifact, and runs a command in
process; tests/unit/release/test_proposal.py, test_propose_fuzz_corpus.py
and test_propose_mise_lock.py share it.
"""

from __future__ import annotations

import base64
import json
import os
import sys
from typing import TYPE_CHECKING

from belt import decoded, findings, launcher
from belt.release import proposal
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    import pytest

    from tests.support import standins

REPO = "monumental-archive/under-test"
OID = "c" * 40
MAIN = "a" * 40
BRANCH_HEAD = "b" * 40
OLD_MAIN = "d" * 40

# gh: every call logged, one line each, and its whole argv to
# ${STATE}/argv, one line each with a --body's text written `<body>`
# and a --comment's `<comment>` (the texts themselves are kept in
# ${STATE}/body and ${STATE}/comment). A read of a branch's head answers
# from ${STATE}/refs (`<ref> <sha>` lines), or nothing. A tree read
# answers ${STATE}/tree-<sha> (default an empty tree), a blob read
# ${STATE}/blob-<sha>, a compare ${STATE}/merge-base (MAIN until a row
# says otherwise), and the open pull requests ${STATE}/open. The commit
# read answers ${STATE}/verified (default true); the commit mutation
# keeps its request and answers ${STATE}/oid (default OID), or with a
# ${STATE}/stale file that text, the forge's answer to a branch that is
# not at its expectedHeadOid, which gh prints whole and exits 1. A call listed
# in ${STATE}/refuse, made as a call the run cannot survive (--include),
# is refused as the forge refused #633, and a pr subcommand with a
# ${STATE}/pr-fails-<subcommand> file fails.
GH = """\
#!/usr/bin/env bash
set -uo pipefail
log() { printf '%s\\n' "$*" >> "${STATE}/calls"; }
argv=("$@")
for i in "${!argv[@]}"; do
  [[ ${argv[i]} != --body ]] || argv[i + 1]="<body>"
  [[ ${argv[i]} != --comment ]] || argv[i + 1]="<comment>"
done
printf '%s\\n' "${argv[*]}" >> "${STATE}/argv"
headers() {
  [[ " $* " == *" --include "* ]] || return 0
  printf 'HTTP/2.0 %s\\r\\nX-Github-Request-Id: STUB:633\\r\\n\\r\\n' \\
    "${status:-200 OK}"
}
refused() {
  [[ " ${*:2} " == *" --include "* ]] || return 1
  [[ -f ${STATE}/refuse ]] && grep -qxF "$1" "${STATE}/refuse" || return 1
  status="403 Forbidden" headers "${@:2}"
  echo "gh: Resource not accessible by integration (HTTP 403)" >&2
  exit 1
}
if [[ $1 == api && $2 == graphql ]]; then
  cat > "${STATE}/commit-request"
  log graphql createCommitOnBranch
  refused "graphql createCommitOnBranch" "$@"
  headers "$@"
  if [[ -f ${STATE}/stale ]]; then cat "${STATE}/stale"; exit 1; fi
  cat "${STATE}/oid" 2> /dev/null || echo "${OID}"
  exit 0
fi
if [[ $1 == api ]]; then
  path=$2 method=GET
  for ((i = 1; i <= $#; i++)); do
    [[ ${!i} != --method ]] || { j=$((i + 1)); method=${!j}; }
  done
  log "${method} ${path}"
  refused "${method} ${path}" "$@"
  case "${method} ${path}" in
    "GET repos/"*"/git/matching-refs/heads/"*)
      headers "$@"
      awk -v r="${path#*/git/matching-refs/heads/}" '$1 == r { print $2 }' \\
        "${STATE}/refs"
      ;;
    "GET repos/"*"/git/trees/"*"?recursive=1")
      sha=${path#*/git/trees/}
      headers "$@"
      cat "${STATE}/tree-${sha%\\?*}" 2> /dev/null \\
        || echo '{"truncated": false, "tree": []}'
      ;;
    "GET repos/"*"/compare/"*) headers "$@"; cat "${STATE}/merge-base" ;;
    "GET repos/"*"/git/blobs/"*)
      headers "$@"
      cat "${STATE}/blob-${path##*/}"
      ;;
    "GET repos/"*"/pulls?"*)
      headers "$@"
      cat "${STATE}/open" 2> /dev/null
      ;;
    "GET users/"*) headers "$@"; echo 4242 ;;
    "GET repos/"*"/commits/"*)
      headers "$@"
      cat "${STATE}/verified" 2> /dev/null || echo true
      ;;
    *) headers "$@" ;;
  esac
  exit 0
fi
if [[ $1 == pr ]]; then
  # No checkout in the propose job: a call naming no repository is the
  # one gh refuses there ("not a git repository").
  repo=""
  for ((i = 1; i < $#; i++)); do
    [[ ${!i} != --repo ]] || { j=$((i + 1)); repo=${!j}; }
  done
  if [[ ${repo} != "${GITHUB_REPOSITORY}" ]]; then
    echo "failed to run git: fatal: not a git repository" >&2
    exit 1
  fi
  log pr "$2"
  if [[ -f ${STATE}/pr-fails-$2 ]]; then echo "gh: HTTP 502" >&2; exit 1; fi
  if [[ $2 == create ]]; then echo "https://github.com/${repo}/pull/18"; fi
  if [[ $2 == edit ]]; then echo "https://github.com/${repo}/pull/$3"; fi
  while [[ $# -gt 0 ]]; do
    [[ $1 != --body ]] || printf '%s' "$2" > "${STATE}/body"
    [[ $1 != --comment ]] || printf '%s' "$2" > "${STATE}/comment"
    shift
  done
  exit 0
fi
echo "gh stub: refusing '$*'" >&2
exit 1
"""


class Forge:
    """A scratch directory with the stubbed gh first on PATH."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        command: str,
        store: standins.Store,
    ) -> None:
        """Lay out the stub, its state and an empty artifact."""
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.command = command
        self.tmp = tmp_path
        self.state = self.tmp / "state"
        self.state.mkdir()
        self.artifact = self.tmp / "artifact"
        self.artifact.mkdir()
        stubs = self.tmp / "stubs"
        store.plant(stubs / "gh", GH)
        (self.state / "refs").write_text(f"main {MAIN}\n")
        (self.state / "merge-base").write_text(f"{MAIN}\n")
        self.env = {
            "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
            "MISE_INSTALLS_DIR": str(stubs),
            "STATE": str(self.state),
            "OID": OID,
            "GH_TOKEN": support.FAKE_CREDENTIAL,
            "GITHUB_REPOSITORY": REPO,
            "DEFAULT_BRANCH": "main",
            "APP_SLUG": "org-tag-mint",
            "HEAD_REF": "renovate/canon",
            "HEAD_SHA": BRANCH_HEAD,
            "GITHUB_SERVER_URL": "https://github.example",
            "GITHUB_RUN_ID": "99",
            "CANDIDATES": str(self.artifact),
            "GITHUB_OUTPUT": str(self.tmp / "output"),
            "ORG_FINDINGS": "",
        }
        monkeypatch.setattr(sys, "argv", [command])

    def plant(self, path: str, text: str = "x") -> Path:
        """Write a file into the artifact at a repository path.

        Returns:
            Its path.

        """
        where = self.artifact / path
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text(text)
        return where

    def branch(self, name: str, oid: str, files: Mapping[str, bytes]) -> None:
        """Point a branch at a commit whose tree holds `files`."""
        refs = self.state / "refs"
        kept = [r for r in refs.read_text().splitlines() if r.split(" ")[0] != name]
        refs.write_text("".join(f"{r}\n" for r in (*kept, f"{name} {oid}")))
        self.commit_tree(oid, files)

    def commit_tree(self, oid: str, files: Mapping[str, bytes]) -> None:
        """Give a commit a tree that holds `files`."""
        ids = {path: proposal.blob_id(text) for path, text in files.items()}
        for path, text in files.items():
            # As the forge answers it: base64, a newline every 60 characters.
            (self.state / f"blob-{ids[path]}").write_bytes(base64.encodebytes(text))
        entries = [
            {"path": path, "mode": "100644", "type": "blob", "sha": sha}
            for path, sha in ids.items()
        ]
        (self.state / f"tree-{oid}").write_text(
            json.dumps({"truncated": False, "tree": entries})
        )

    def cut_from(self, files: Mapping[str, bytes]) -> None:
        """Cut the proposal's branch from an older main, OLD_MAIN, of `files`."""
        (self.state / "merge-base").write_text(f"{OLD_MAIN}\n")
        self.commit_tree(OLD_MAIN, files)

    def inputs(self, *unset: str) -> None:
        """Set the step's inputs, with `unset` ones left out."""
        for name, value in self.env.items():
            if name in unset:
                self.monkeypatch.delenv(name, raising=False)
            else:
                self.monkeypatch.setenv(name, value)

    def run(self, mode: str, *unset: str) -> tuple[int, str, str]:
        """Run one mode in process, with `unset` inputs left out.

        Returns:
            The status, and what it printed to stdout and stderr.

        """
        self.inputs(*unset)
        self.capfd.readouterr()
        self.monkeypatch.setattr(sys, "argv", sys.argv)
        self.monkeypatch.setattr(findings, "_count", [0])
        status = launcher.launch([self.command, mode])
        out, err = self.capfd.readouterr()
        return status, out, err

    def calls(self) -> list[str]:
        """Read back the forge calls, in order.

        Returns:
            One line per call; none when it made none.

        """
        log = self.state / "calls"
        return log.read_text().splitlines() if log.exists() else []

    def argv(self) -> list[str]:
        """Read back each forge call's whole argv, in order.

        Returns:
            One line per call, a --body's text written `<body>` and a
            --comment's `<comment>`.

        """
        return (self.state / "argv").read_text().splitlines()

    def commit(self) -> dict[str, object]:
        """Read the createCommitOnBranch input the run sent.

        Returns:
            The mutation's input.

        """
        sent = decoded.as_object(
            decoded.load_json((self.state / "commit-request").read_bytes()), "request"
        )
        variables = decoded.as_object(sent["variables"], "variables")
        return decoded.as_object(variables["input"], "input")

    def added(self) -> dict[str, bytes]:
        """Read the files the commit the run sent adds.

        Returns:
            Each added path's contents, in the commit's order.

        """
        changes = decoded.as_object(self.commit()["fileChanges"], "fileChanges")
        added = {}
        for entry in decoded.as_array(changes["additions"], "additions"):
            addition = decoded.as_object(entry, "addition")
            path = decoded.as_str(addition["path"], "path")
            text = decoded.as_str(addition["contents"], "contents")
            added[path] = base64.b64decode(text)
        return added

    def removed(self) -> list[object]:
        """Read the deletions the commit the run sent makes.

        Returns:
            Each one, as sent, in the commit's order.

        """
        changes = decoded.as_object(self.commit()["fileChanges"], "fileChanges")
        return decoded.as_array(changes["deletions"], "deletions")
