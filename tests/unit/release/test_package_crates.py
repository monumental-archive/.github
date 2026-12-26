"""Run the crate build's Package step on a stub cargo.

#1273: the crate job cannot compile a pgrx extension, and the class
once read that as "never publish it" - so edtf-postgres sat at 1.2.3 on
crates.io, pointing readers at a repository the crate had left. The
extension, which the step reads from cargo metadata and no caller names
(#2966), is left out of the verified `cargo package`, then packaged by
a second `cargo package --workspace --no-verify` run, which must
rewrite every verified crate byte for byte.

#1310: `cargo package` does not read the `publish` key, so a
`publish = false` member's crate was a release subject - hashed,
planned, and fetched back from static.crates.io by the verifier, which
would fail on a crate the registry never received. The step now keeps
exactly the crates belt/release/crates_io_members.py names (the module
the publisher reads too) and fails by name on one it names that cargo
did not write.

WHAT RUNS. `package_crates.main`, ended as the launcher ends it, in a
directory the row made, with a stub `cargo` first on PATH. The steps
that hash and plan the crates it leaves in target/package are the
workflow's: tests/repo/release/test_package_crates.py runs them.

THE STUB IS CARGO'S MEASURED SHAPE. Measured 2026-11-16 on a fixture
workspace with real cargo 1.97.1 (three members: one plain, one whose
lib.rs is `compile_error!`, one with `publish = false`):

  cargo package --workspace --locked --exclude fx-bad
      writes fx-good and fx-priv (`publish = false` is packaged too)
  cargo package --workspace --locked --no-verify
      writes all three, fx-bad included, and the two crates of the
      first run come out byte-identical (`shasum -c` OK)

and the issue's own measurement on edtf 32a8e84: the verified run of
`edtf-postgres` fails compiling `pgrx-pg-sys`, the `--no-verify` run
writes six crates. Measured 2026-12-22, cargo 1.97.1 (#2960): the
`--no-verify` run that reaches a cargo-fuzz harness depending on its
crate by a bare path exits 101, "all dependencies must have a version
requirement specified when packaging". So the stub refuses a verified
run that reaches a member it cannot compile, refuses any run that
reaches a harness, and writes every member not `--exclude`d - on
`--no-verify` from STUB_SECOND when a row plants different bytes there,
which is the one way the equality check can be reached at all. A member
in STUB_LOST has its crate gone after `--no-verify` (#3069). That is no
shape of cargo's: 1.97.1 leaves the first run's crate where a second run
writes none (measured 2026-12-24).
"""

import hashlib
import json
import os
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from belt import launcher
from belt.release import package_crates
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

VERSION = "1.3.4"
EXTENSION = "edtf-postgres"
MEMBERS = ("edtf-core", "edtf-cli", EXTENSION)
# A member that does not compile, and is no pgrx extension.
BROKEN = "edtf-broken"
HARNESS = "edtf-core-fuzz"
# The one verified run of a workspace that leaves no member out.
ONE_RUN = ["package --workspace --locked"]

CARGO_STUB = """#!/usr/bin/env bash
# Stub `cargo`, in cargo's measured shape. `metadata` answers
# STUB_METADATA, or fails saying STUB_REFUSAL where that is set.
# `package`: a verified run that reaches a member of
# STUB_UNCOMPILABLE fails the way the pgrx crate does; any run that
# reaches STUB_HARNESS fails on its bare path; every member not
# --exclude'd is written whatever its `publish` key says (cargo package
# does not read it); --no-verify writes from STUB_SECOND when the row
# planted bytes there; a member in STUB_UNWRITTEN is never written, and
# one in STUB_LOST has its crate taken away by --no-verify.
set -euo pipefail
if [[ $1 == metadata ]]; then
  if [[ -n ${STUB_REFUSAL-} ]]; then echo "${STUB_REFUSAL}" >&2; exit 101; fi
  cat "${STUB_METADATA}"
  exit 0
fi
printf '%s\\n' "$*" >> "${STUB_LOG}"
[[ $1 == package ]] || { echo "cargo stub: refusing $*" >&2; exit 101; }
excluded=" "
verify=1
while [[ $# -gt 0 ]]; do
  case $1 in
    --exclude) excluded="${excluded}$2 "; shift ;;
    --no-verify) verify=0 ;;
  esac
  shift
done
mkdir -p target/package
for m in ${STUB_MEMBERS}; do
  if [[ ${excluded} == *" ${m} "* ]]; then continue; fi
  if [[ ${m} == "${STUB_HARNESS}" ]]; then
    echo "error: all dependencies must have a version requirement" >&2
    exit 101
  fi
  if [[ " ${STUB_UNWRITTEN} " == *" ${m} "* ]]; then continue; fi
  if [[ ${verify} -eq 1 && " ${STUB_UNCOMPILABLE} " == *" ${m} "* ]]; then
    echo "error: failed to compile ${m}" >&2
    exit 101
  fi
  if [[ ${verify} -eq 0 && " ${STUB_LOST} " == *" ${m} "* ]]; then
    rm "target/package/${m}-${STUB_VERSION}.crate"
    continue
  fi
  src="${STUB_FIRST}/${m}-${STUB_VERSION}.crate"
  if [[ ${verify} -eq 0 && -f ${STUB_SECOND}/${m}-${STUB_VERSION}.crate ]]; then
    src="${STUB_SECOND}/${m}-${STUB_VERSION}.crate"
  fi
  cp "${src}" target/package/
done
"""


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the helper by its command, as a run outside mise does (#1934).

    An in-process call reads argv, whatever task runs this suite; an
    empty ORG_FINDINGS records nothing (unset on a runner records to the
    job's file, #1976).
    """
    monkeypatch.setattr(sys, "argv", ["package-crates"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise")


def crate_bytes(member: str) -> bytes:
    """Make the stand-in bytes the first run writes for one member.

    Returns:
        Distinct bytes per member, so each digest names its crate.

    """
    return f"{member} {VERSION} packaged\n".encode()


def crates(*members: str) -> dict[str, bytes]:
    """Name the crates of some members, as the first run writes them.

    Returns:
        Each crate's file name to its bytes.

    """
    return {f"{m}-{VERSION}.crate": crate_bytes(m) for m in members}


def metadata(
    members: tuple[str, ...], publish: dict[str, list[str]]
) -> dict[str, object]:
    """Build `cargo metadata --no-deps` for a workspace, as cargo shapes it.

    Returns:
        The fields the helper reads: members, ids, versions, `publish`
        (null where the row sets none), cargo-fuzz's marker on HARNESS,
        and on EXTENSION the dependency and the majors that make a pgrx
        extension.

    """
    ids = {m: f"path+file:///work/{m}#{VERSION}" for m in members}
    return {
        "packages": [
            {
                "name": m,
                "version": VERSION,
                "id": ids[m],
                "publish": publish.get(m),
                "metadata": {"cargo-fuzz": True} if m == HARNESS else None,
                "dependencies": [{"name": "pgrx"}] if m == EXTENSION else [],
                "features": {"pg17": [], "pg18": []} if m == EXTENSION else {},
            }
            for m in members
        ],
        "workspace_members": list(ids.values()),
        "target_directory": "/work/target",
    }


@dataclass(frozen=True)
class Job:
    """The job's workspace, its stub cargo, and what the step left there."""

    root: Path
    monkeypatch: pytest.MonkeyPatch
    capfd: pytest.CaptureFixture[str]

    def workspace(
        self,
        *members: str,
        publish: dict[str, list[str]] | None = None,
        second: dict[str, bytes] | None = None,
        unwritten: str = "",
        lost: str = "",
    ) -> None:
        """Lay out a workspace of these members.

        Args:
            members: the members cargo packages.
            publish: each member's `publish` key, where the row sets one.
            second: bytes the --no-verify run writes instead, per member.
            unwritten: members cargo writes no crate for, space-separated.
            lost: members whose crate the --no-verify run takes away,
                space-separated.

        """
        self.answer(json.dumps(metadata(members, publish or {})))
        for name, data in crates(*members).items():
            (self.root / "first" / name).write_bytes(data)
        for member, data in (second or {}).items():
            (self.root / "second" / f"{member}-{VERSION}.crate").write_bytes(data)
        self.monkeypatch.setenv("STUB_MEMBERS", " ".join(members))
        self.monkeypatch.setenv("STUB_UNWRITTEN", unwritten)
        self.monkeypatch.setenv("STUB_LOST", lost)

    def answer(self, document: str) -> None:
        """Have `cargo metadata` print this."""
        (self.root / "metadata.json").write_text(document)

    def package(self) -> tuple[int, str, str]:
        """Run the step, ended as the launcher ends it.

        Returns:
            The status, stdout and stderr.

        """
        status = launcher.ended(lambda: package_crates.main([]))
        return status, *self.capfd.readouterr()

    def cargo(self) -> list[str]:
        """Read back the `cargo package` runs.

        Returns:
            Each run's arguments, in order.

        """
        return (self.root / "cargo.log").read_text().splitlines()

    def left(self) -> dict[str, bytes]:
        """Read back the crates the hash step will find.

        Returns:
            Each crate's file name to its bytes.

        """
        packaged = self.root / "work" / "target" / "package"
        return {p.name: p.read_bytes() for p in packaged.iterdir()}


@pytest.fixture
def job(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Job:
    """Stand the stub cargo on PATH and the row in the workspace's root.

    Returns:
        The job, its workspace not laid out yet.

    """
    for name in ("first", "second", "work"):
        (tmp_path / name).mkdir()
    stub = store.plant(tmp_path / "bin" / "cargo", CARGO_STUB)
    for name, value in {
        "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}",
        "STUB_LOG": str(tmp_path / "cargo.log"),
        "STUB_METADATA": str(tmp_path / "metadata.json"),
        "STUB_FIRST": str(tmp_path / "first"),
        "STUB_SECOND": str(tmp_path / "second"),
        "STUB_UNCOMPILABLE": f"{EXTENSION} {BROKEN}",
        "STUB_HARNESS": HARNESS,
        "STUB_VERSION": VERSION,
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path / "work")
    return Job(tmp_path, monkeypatch, capfd)


# Which runs package the workspace (#1273, #2960).
def test_every_member_verified_is_one_run(job: Job) -> None:
    """No --no-verify run when nothing is left out."""
    job.workspace("edtf-core", "edtf-cli")
    assert job.package() == (0, "", "")
    assert job.cargo() == ONE_RUN
    assert job.left() == crates("edtf-core", "edtf-cli")


def test_the_step_reads_no_exclusion_from_its_environment(
    job: Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The workspace says what is left out, not EXCLUDE_FLAGS (#2966)."""
    monkeypatch.setenv("EXCLUDE_FLAGS", "--exclude edtf-cli")
    job.workspace("edtf-core", "edtf-cli")
    assert job.package() == (0, "", "")
    assert job.cargo() == ONE_RUN


def test_an_extension_is_packaged_by_a_second_run(job: Job) -> None:
    """Ship edtf's extension, uncompiled, though no caller names it."""
    job.workspace(*MEMBERS)
    assert job.package() == (0, "", "")
    assert job.cargo() == [
        f"package --workspace --locked --exclude {EXTENSION}",
        "package --workspace --locked --no-verify",
    ]
    assert job.left() == crates(*MEMBERS)


def test_the_second_run_leaves_a_harness_out(job: Job) -> None:
    """It packages the extension, and no fuzz harness (#2960)."""
    job.workspace(*MEMBERS, HARNESS, publish={HARNESS: []})
    assert job.package() == (0, "", "")
    assert job.cargo() == [
        f"package --workspace --locked --exclude {EXTENSION} --exclude {HARNESS}",
        f"package --workspace --locked --no-verify --exclude {HARNESS}",
    ]
    assert job.left() == crates(*MEMBERS)


def test_a_harness_alone_starts_no_second_run(job: Job) -> None:
    """With no extension, there is nothing left to package."""
    job.workspace("edtf-core", "edtf-cli", HARNESS, publish={HARNESS: []})
    assert job.package() == (0, "", "")
    assert job.cargo() == [f"package --workspace --locked --exclude {HARNESS}"]
    assert job.left() == crates("edtf-core", "edtf-cli")


# The verified bytes are the bytes that ship (#1273).
def test_each_crate_rewritten_differently_is_named_with_both_digests(
    job: Job,
) -> None:
    """The verified bytes must be the bytes hashed and published."""
    planted = b"not the bytes that were verified\n"
    now = hashlib.sha256(planted).hexdigest()
    job.workspace(
        "edtf-core",
        "edtf-dates",
        "edtf-cli",
        EXTENSION,
        second={"edtf-core": planted, "edtf-cli": planted},
    )
    assert job.package() == (
        1,
        "",
        "".join(
            f"::error::package-crates: {m}-{VERSION}.crate changed when"
            " packaged again without verifying:"
            f" {hashlib.sha256(crate_bytes(m)).hexdigest()} verified, {now} now\n"
            for m in ("edtf-cli", "edtf-core")
        ),
    )


def test_a_verified_crate_gone_after_the_second_run_is_named(job: Job) -> None:
    """Its own line, beside a changed crate's, and no KeyError (#3069)."""
    planted = b"not the bytes that were verified\n"
    job.workspace(*MEMBERS, second={"edtf-core": planted}, lost="edtf-cli")
    assert job.package() == (
        1,
        "",
        (
            f"::error::package-crates: edtf-cli-{VERSION}.crate was not written"
            " when packaged again without verifying\n"
            f"::error::package-crates: edtf-core-{VERSION}.crate changed when"
            " packaged again without verifying:"
            f" {hashlib.sha256(crate_bytes('edtf-core')).hexdigest()} verified,"
            f" {hashlib.sha256(planted).hexdigest()} now\n"
        ),
    )


def test_a_changed_extension_crate_alone_is_not_a_mismatch(job: Job) -> None:
    """Only crates the verified run wrote are compared."""
    first_written = b"first written here\n"
    job.workspace(*MEMBERS, second={EXTENSION: first_written})
    assert job.package() == (0, "", "")
    assert job.left() == crates(*MEMBERS) | {
        f"{EXTENSION}-{VERSION}.crate": first_written
    }


def test_a_verified_run_that_wrote_nothing_is_refused(job: Job) -> None:
    """A workspace of extensions alone leaves nothing to compare (#1384)."""
    job.workspace(EXTENSION)
    assert job.package() == (
        1,
        "",
        "::error::package-crates: cargo package wrote no crate to verify\n",
    )
    assert job.cargo() == [f"package --workspace --locked --exclude {EXTENSION}"]


# The set is cut to what crates.io receives (#1310).
def test_a_crate_crates_io_never_receives_is_removed(job: Job) -> None:
    """`publish = false`, or another registry only: packaged, then cut."""
    job.workspace(
        "edtf-core",
        "edtf-mirror",
        "edtf-cli",
        "edtf-internal",
        publish={
            "edtf-cli": ["crates-io"],
            "edtf-internal": [],
            "edtf-mirror": ["x"],
        },
    )
    assert job.package() == (
        0,
        "".join(
            f"{m}-{VERSION}.crate is not published to crates.io (publish key);"
            " not a release subject\n"
            for m in ("edtf-internal", "edtf-mirror")
        ),
        "",
    )
    assert job.cargo() == ONE_RUN
    assert job.left() == crates("edtf-core", "edtf-cli")


def test_a_publish_false_extension_is_removed_too(job: Job) -> None:
    """Packaged by the --no-verify run, then cut like any other."""
    job.workspace(*MEMBERS, publish={EXTENSION: []})
    assert job.package() == (
        0,
        (
            f"{EXTENSION}-{VERSION}.crate is not published to crates.io"
            " (publish key); not a release subject\n"
        ),
        "",
    )
    assert job.left() == crates("edtf-core", "edtf-cli")


def test_each_named_crate_cargo_did_not_write_fails_by_name(job: Job) -> None:
    """Nothing the publisher will upload goes unhashed."""
    job.workspace(*MEMBERS, unwritten=f"edtf-cli {EXTENSION}")
    assert job.package() == (
        1,
        "",
        "".join(
            f"::error::package-crates: {m} {VERSION} publishes to crates.io,"
            f" but cargo package wrote no {m}-{VERSION}.crate\n"
            for m in ("edtf-cli", EXTENSION)
        ),
    )


# A cargo that fails, or answers something else, ends the step.
def test_a_failing_cargo_package_fails_with_its_status(job: Job) -> None:
    """A member that does not compile: cargo's 101 is the step's."""
    job.workspace("edtf-core", BROKEN)
    assert job.package() == (
        support.CARGO_FAILED,
        "",
        (
            f"error: failed to compile {BROKEN}\n"
            "package-crates: cargo package --workspace --locked exited"
            f" {support.CARGO_FAILED}\n"
        ),
    )
    assert job.cargo() == ONE_RUN


def test_a_failing_cargo_metadata_fails_with_its_status(
    job: Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cargo's own status and message, and no member set."""
    monkeypatch.setenv("STUB_REFUSAL", "error: lock file needs updating")
    assert job.package() == (
        support.CARGO_FAILED,
        "",
        (
            "error: lock file needs updating\n"
            f"package-crates: {support.METADATA} exited {support.CARGO_FAILED}\n"
        ),
    )


def test_metadata_not_cargo_s_shape_fails_by_field(job: Job) -> None:
    """An unread member set is never an empty one."""
    job.workspace("edtf-core", "edtf-cli")
    job.answer('{"packages": []}')
    assert job.package() == (
        1,
        "",
        "::error::package-crates: cargo metadata's workspace_members is not a list\n",
    )
