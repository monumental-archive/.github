"""Run the shipped crate build's Package, hash and plan steps on stubs.

#1273: `exclude` meant two things. edtf passes `exclude: edtf-postgres`
because the crate job cannot compile the extension, and the class also
read that one list as "never publish it" - so edtf-postgres sat at
1.2.3 on crates.io, pointing readers at a repository the crate had
left. `exclude` now means only "this job cannot compile it": the
member is left out of `cargo test` and the verified `cargo package`,
then packaged by a second `cargo package --workspace --no-verify` run,
which must rewrite every verified crate byte for byte.

#1310: `cargo package` does not read the `publish` key, so a
`publish = false` member's crate was a release subject - hashed,
planned, and fetched back from static.crates.io by the verifier, which
would fail on a crate the registry never received. The Package step
now keeps exactly the crates belt/release/crates_io_members.py names
(the module the publisher reads too) and fails by name on one it names
that cargo did not write.

WHAT RUNS. The Package step's helper, belt/release/package_crates.py
(#1384), its `main` called in this process (#1698) and, where a row
ends in a refusal, ended as the launcher ends it, then the `run:`
bodies of `Compute the subject manifest` and `Emit the inventory
plan`, cut out of `.github/workflows/build-rust-crate.yml` as shipped,
in order, the two bodies under `bash -c`, with a stub `cargo` first on
PATH. The helper's rows that read no workflow, its help and a failing
`cargo metadata`, are tests/unit/release/test_package_crates.py's.
`sha256sum`, `sed` and `jq` are the real ones; GITHUB_OUTPUT is a real
file the hash step writes and the test reads back. One row holds the
shipped Package step to the helper call, so what runs here is what the
job runs.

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
requirement specified when packaging". So the stub refuses a verified run that reaches
the uncompilable member, refuses any run that reaches a harness, and
writes every member not `--exclude`d - on `--no-verify` from
STUB_SECOND when a row plants different bytes there, which is the one
way the equality check can be reached at all.
"""

import hashlib
import itertools
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pytest

from belt import decoded, launcher, workflow_yaml
from belt.release import package_crates
from tests.repo import support as repo_support
from tests.support import shared as support

CANON = repo_support.CANON
WORKFLOW = CANON / ".github" / "workflows" / "build-rust-crate.yml"
VERSION = "1.3.4"
MEMBERS = ("edtf-core", "edtf-cli", "edtf-postgres")
UNCOMPILABLE = "edtf-postgres"
HARNESS = "edtf-core-fuzz"
COMMAND = "package-crates"
STEPS = (
    "Compute the subject manifest",
    "Emit the inventory plan (which packages these crates ship)",
)

CARGO_STUB = """#!/usr/bin/env bash
# Stub `cargo`, in cargo's measured shape. `metadata` answers
# STUB_METADATA. `package`: a verified run that reaches
# STUB_UNCOMPILABLE fails the way the pgrx crate does; any run that
# reaches STUB_HARNESS fails on its bare path; every member not
# --exclude'd is written whatever its `publish` key says (cargo package
# does not read it); --no-verify writes from STUB_SECOND when the row
# planted bytes there; a member in STUB_UNWRITTEN is never written.
set -euo pipefail
if [[ $1 == metadata ]]; then cat "${STUB_METADATA}"; exit 0; fi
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
  if [[ ${verify} -eq 1 && ${m} == "${STUB_UNCOMPILABLE}" ]]; then
    echo "error: failed to compile pgrx-pg-sys" >&2
    exit 101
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


def step_body(name: str) -> str:
    """Read one step's `run:` value from the shipped workflow (#1840).

    Returns:
        The value, as the runner hands it to bash: a one-line `run:` is
        its text, its quotes YAML's, not the command's.

    """
    document = workflow_yaml.document(WORKFLOW)
    (run,) = [
        s["run"]
        for job in workflow_yaml.jobs(document).values()
        for s in workflow_yaml.steps(job)
        if s.get("name") == name
    ]
    return decoded.as_str(run, "run")


def crate_bytes(member: str) -> bytes:
    """Make the stand-in bytes the first run writes for one member.

    Returns:
        Distinct bytes per member, so each digest names its crate.

    """
    return f"{member} {VERSION} packaged\n".encode()


def digest(member: str) -> str:
    """Hash a member's first-run crate.

    Returns:
        The hex digest the subject manifest should carry.

    """
    return hashlib.sha256(crate_bytes(member)).hexdigest()


@dataclass
class Run:
    """What the three steps did, read back from their files."""

    returncode: int
    stdout: str
    stderr: str
    cargo: list[str]
    packaged: list[str]
    outputs: str
    plan: list[dict[str, object]]

    def manifest(self) -> str:
        """Read the `subjects` output, as the next job would.

        Returns:
            The body between the heredoc markers.

        """
        body = self.outputs.split("subjects<<SUBJECTS_EOF\n", 1)[1]
        return body.split("SUBJECTS_EOF\n", 1)[0]


def metadata(publish: dict[str, list[str] | None]) -> dict[str, object]:
    """Build `cargo metadata --no-deps` for a workspace, as cargo shapes it.

    Returns:
        The fields the helper reads: members, ids, versions, `publish`,
        and cargo-fuzz's marker on HARNESS.

    """
    ids = {m: f"path+file:///work/{m}#{VERSION}" for m in publish}
    return {
        "packages": [
            {
                "name": m,
                "version": VERSION,
                "id": ids[m],
                "publish": key,
                "metadata": {"cargo-fuzz": True} if m == HARNESS else None,
            }
            for m, key in publish.items()
        ],
        "workspace_members": list(ids.values()),
        "target_directory": "/work/target",
    }


@dataclass(frozen=True)
class Job:
    """One row's workspace and the resolve step's flags.

    Attributes:
        excludes: EXCLUDE_FLAGS, as `belt exclude-flags` prints them.
        second: bytes the --no-verify run writes instead, per member.
        members: the workspace members cargo packages.
        publish: each member's `publish` key as cargo metadata reports
            it, where the row sets one; unset (null) otherwise.
        unwritten: members cargo package writes no crate for.

    """

    excludes: str
    second: dict[str, bytes] | None = None
    members: tuple[str, ...] = MEMBERS
    publish: dict[str, list[str]] | None = None
    unwritten: tuple[str, ...] = ()


@dataclass
class Packaging:
    """One workspace laid out for the job: its env, tree and logs."""

    environ: dict[str, str]
    work: Path
    cargo_log: Path
    outputs: Path
    bodies: list[str]

    def ran(self, status: int, said: tuple[str, str]) -> Run:
        """Run the shipped step bodies after the helper, as the job does.

        Returns:
            The run's status, output, cargo log and what it left behind.

        """
        out, err = said
        work = self.work
        for body in self.bodies:
            if status != 0:
                break
            result = subprocess.run(
                ["bash", "-c", body],
                env=self.environ,
                capture_output=True,
                text=True,
                cwd=work,
            )
            out, err = out + result.stdout, err + result.stderr
            status = result.returncode
        log = self.cargo_log
        return Run(
            status,
            out,
            err,
            log.read_text().splitlines() if log.exists() else [],
            sorted(p.name for p in (work / "target" / "package").glob("*.crate")),
            self.outputs.read_text(),
            read_plan(work / "plan" / "plan.json"),
        )


class Package(Protocol):
    """What the `package` fixture hands a row."""

    def __call__(
        self,
        excludes: str,
        second: dict[str, bytes] | None = ...,
        members: tuple[str, ...] = ...,
        publish: dict[str, list[str]] | None = ...,
        unwritten: tuple[str, ...] = ...,
    ) -> Packaging:
        """Run package."""
        ...


@pytest.fixture
def package(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    canon: repo_support.Canon,
    env: support.Env,
) -> Package:
    """Lay out a workspace for the job, the arguments `Job`'s fields.

    Returns:
        A function that lays out one workspace and returns it.

    """
    made = itertools.count()

    def lay_out(
        excludes: str,
        second: dict[str, bytes] | None = None,
        members: tuple[str, ...] = MEMBERS,
        publish: dict[str, list[str]] | None = None,
        unwritten: tuple[str, ...] = (),
    ) -> Packaging:
        job = Job(excludes, second, members, publish, unwritten)
        tmp = tmp_path / f"job{next(made)}"
        stubs, first, planted, work = (
            tmp / n for n in ("bin", "first", "second", "work")
        )
        for p in (stubs, first, planted, work):
            p.mkdir(parents=True)
        (stubs / "cargo").write_text(CARGO_STUB)
        (stubs / "cargo").chmod(0o755)
        # The inventory step reads the policy the release asserts.
        canon(work / ".org-canon", "slsa/assert-policy.json")
        keys = {m: (job.publish or {}).get(m) for m in job.members}
        (tmp / "metadata.json").write_text(json.dumps(metadata(keys)))
        for m in job.members:
            (first / f"{m}-{VERSION}.crate").write_bytes(crate_bytes(m))
        for m, b in (job.second or {}).items():
            (planted / f"{m}-{VERSION}.crate").write_bytes(b)
        log, outputs = tmp / "cargo.log", tmp / "github_output"
        outputs.touch()
        environ = env(
            PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}",
            EXCLUDE_FLAGS=job.excludes,
            UNTRUSTED_VERSION=VERSION,
            GITHUB_OUTPUT=str(outputs),
            STUB_LOG=str(log),
            STUB_MEMBERS=" ".join(job.members),
            STUB_UNCOMPILABLE=UNCOMPILABLE,
            STUB_HARNESS=HARNESS,
            STUB_VERSION=VERSION,
            STUB_FIRST=str(first),
            STUB_SECOND=str(planted),
            STUB_METADATA=str(tmp / "metadata.json"),
            STUB_UNWRITTEN=" ".join(job.unwritten),
        )
        # Read before the step's world is set: yq answers from the canon.
        bodies = [step_body(name) for name in STEPS]
        for name, value in environ.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(work)
        monkeypatch.setattr(sys, "argv", [COMMAND])
        return Packaging(environ, work, log, outputs, bodies)

    return lay_out


def read_plan(plan: Path) -> list[dict[str, object]]:
    """Read the plan the step wrote, if it wrote one.

    Returns:
        Its entries; none when there is no plan.

    """
    if not plan.exists():
        return []
    listed = decoded.as_array(decoded.load_json(plan.read_bytes()), "the plan")
    return [decoded.as_object(e, "a plan entry") for e in listed]


ALL = sorted(f"{m}-{VERSION}.crate" for m in MEMBERS)
EXCLUDE = f"--exclude {UNCOMPILABLE}"
# The one verified run of a workspace packaged with no exclusion.
ONE_RUN: list[str] = ["package --workspace --locked"]


def subject_lines(stdout: str) -> list[str]:
    """Keep the lines that say a crate is not a release subject.

    Returns:
        Those lines, in order.

    """
    return [x for x in stdout.splitlines() if "release subject" in x]


# The job runs the helper these rows run (#1384).
def test_the_shipped_step_calls_the_helper() -> None:
    """Nothing but the call is left in the workflow."""
    # Under the belt's Python (#1543).
    assert step_body("Package") == (
        f'"${{ORG_PYTHON}}" -I "${{ORG_CANON_DIR:?}}" {COMMAND}'
    )


# One row per branch of the Package step (#1273).
def test_an_excluded_member_is_packaged_hashed_and_planned(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """Ship the extension edtf excludes, uncompiled."""
    packaging = package(EXCLUDE)
    status = package_crates.main([])
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert [
        f"package --workspace --locked --exclude {UNCOMPILABLE}",
        "package --workspace --locked --no-verify",
    ] == run.cargo
    assert run.packaged == ALL
    assert (
        "".join(f"{digest(m)}  {m}-{VERSION}.crate\n" for m in sorted(MEMBERS))
        == run.manifest()
    )
    assert {
        "class": "rust-crate",
        "doc": f"sbom-cargo-{UNCOMPILABLE}-crate",
        "artifact": f"{UNCOMPILABLE}-crate",
        "params": {"cargoPackage": UNCOMPILABLE},
    } in run.plan
    assert len(MEMBERS) == len(run.plan)


def test_the_second_run_leaves_a_harness_out(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """It packages what the caller excluded, and no fuzz harness (#2960)."""
    packaging = package(
        f"{EXCLUDE} --exclude {HARNESS}",
        members=(*MEMBERS, HARNESS),
        publish={HARNESS: []},
    )
    status = launcher.ended(lambda: package_crates.main([]))
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.cargo == [
        f"package --workspace --locked --exclude {UNCOMPILABLE} --exclude {HARNESS}",
        f"package --workspace --locked --no-verify --exclude {HARNESS}",
    ]
    assert run.packaged == ALL


def test_a_harness_alone_starts_no_second_run(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """With nothing the caller excluded, there is nothing left to package."""
    packaging = package(
        f"--exclude {HARNESS}",
        members=("edtf-core", "edtf-cli", HARNESS),
        publish={HARNESS: []},
    )
    status = launcher.ended(lambda: package_crates.main([]))
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.cargo == [f"package --workspace --locked --exclude {HARNESS}"]
    assert run.packaged == [f"edtf-cli-{VERSION}.crate", f"edtf-core-{VERSION}.crate"]


def test_a_crate_rewritten_differently_fails_naming_both(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """The verified bytes must be the bytes hashed and published."""
    planted = b"not the bytes that were verified\n"
    packaging = package(EXCLUDE, second={"edtf-core": planted})
    status = package_crates.main([])
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode != 0
    assert (
        f"::error::package-crates: edtf-core-{VERSION}.crate changed when"
        f" packaged again"
        f" without verifying: {digest('edtf-core')} verified,"
        f" {hashlib.sha256(planted).hexdigest()} now\n"
    ) == run.stderr
    assert not run.outputs


def test_a_changed_excluded_crate_alone_is_not_a_mismatch(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """Only crates the verified run wrote are compared."""
    packaging = package(EXCLUDE, second={UNCOMPILABLE: b"first written here\n"})
    status = package_crates.main([])
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert "::error::package-crates: " not in run.stderr


def test_a_verified_run_that_wrote_nothing_is_refused(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """Every member excluded leaves nothing to compare (#1384)."""
    flags = " ".join(f"--exclude {m}" for m in MEMBERS)
    packaging = package(flags)
    status = launcher.ended(lambda: package_crates.main([]))
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert (
        run.stderr
        == "::error::package-crates: cargo package wrote no crate to verify\n"
    )
    assert [f"package --workspace --locked {flags}"] == run.cargo
    assert not run.outputs


def test_a_failing_cargo_fails_the_step_with_its_status(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """The uncompilable member, not excluded: cargo's 101 is the step's."""
    packaging = package("")
    status = launcher.ended(lambda: package_crates.main([]))
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode == support.CARGO_FAILED
    assert run.stderr == (
        "error: failed to compile pgrx-pg-sys\n"
        "package-crates: cargo package --workspace --locked exited 101\n"
    )
    assert run.cargo == ONE_RUN
    assert not run.outputs


# A workspace the job compiles entirely packages once.
def test_one_verified_run_and_every_crate_hashed(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """No --no-verify run when nothing is excluded."""
    compiles = ("edtf-core", "edtf-cli")
    packaging = package("", members=compiles)
    status = package_crates.main([])
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.cargo == ONE_RUN
    assert sorted(f"{m}-{VERSION}.crate" for m in compiles) == run.packaged
    assert (
        "".join(f"{digest(m)}  {m}-{VERSION}.crate\n" for m in sorted(compiles))
        == run.manifest()
    )


def test_a_blank_exclusion_is_no_exclusion(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """Whitespace-only flags take the one-run branch too."""
    packaging = package("  ", members=("edtf-core",))
    status = package_crates.main([])
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.cargo == ONE_RUN


# The Package step keeps exactly the helper's set (#1310).
def test_a_publish_false_member_leaves_every_subject_list(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """Packaged and verified, then removed before anything hashes it."""
    packaging = package(
        "",
        members=("edtf-core", "edtf-cli", "edtf-internal"),
        publish={"edtf-cli": ["crates-io"], "edtf-internal": []},
    )
    status = package_crates.main([])
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.cargo == ONE_RUN
    assert [
        (
            f"edtf-internal-{VERSION}.crate is not published to crates.io"
            " (publish key); not a release subject"
        )
    ] == subject_lines(run.stdout)
    ships = ("edtf-cli", "edtf-core")
    assert [f"{m}-{VERSION}.crate" for m in ships] == run.packaged
    assert (
        "".join(f"{digest(m)}  {m}-{VERSION}.crate\n" for m in ships) == run.manifest()
    )
    assert list(ships) == [
        decoded.as_object(x["params"], "params")["cargoPackage"] for x in run.plan
    ]


def test_another_registry_only_is_not_a_subject(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """A member publishing elsewhere is not crates.io's to serve."""
    packaging = package(
        "", members=("edtf-core", "edtf-mirror"), publish={"edtf-mirror": ["x"]}
    )
    status = package_crates.main([])
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert [f"edtf-core-{VERSION}.crate"] == run.packaged
    assert [
        (
            f"edtf-mirror-{VERSION}.crate is not published to crates.io"
            " (publish key); not a release subject"
        )
    ] == subject_lines(run.stdout)


def test_an_excluded_publish_false_member_is_removed_too(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """Packaged by the --no-verify run, then cut like any other."""
    packaging = package(EXCLUDE, publish={UNCOMPILABLE: []})
    status = package_crates.main([])
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert [
        f"edtf-cli-{VERSION}.crate",
        f"edtf-core-{VERSION}.crate",
    ] == run.packaged
    assert UNCOMPILABLE not in run.manifest()


def test_a_named_crate_cargo_did_not_write_fails_by_name(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """Nothing the publisher will upload goes unhashed."""
    packaging = package("", members=("edtf-core", "edtf-cli"), unwritten=("edtf-cli",))
    status = package_crates.main([])
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode != 0
    assert (
        f"::error::package-crates: edtf-cli {VERSION} publishes to crates.io,"
        f" but cargo package wrote no edtf-cli-{VERSION}.crate\n"
    ) == run.stderr
    assert not run.outputs


# The member set is read from cargo metadata, which must answer.
def test_metadata_not_cargo_s_shape_fails_by_field(
    capfd: pytest.CaptureFixture[str], package: Package
) -> None:
    """An unread member set is never an empty one."""
    packaging = package("", members=("edtf-core", "edtf-cli"))
    Path(packaging.environ["STUB_METADATA"]).write_text('{"packages": []}')
    status = launcher.ended(lambda: package_crates.main([]))
    run = packaging.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert run.stderr == (
        "::error::package-crates: cargo metadata's workspace_members is not a list\n"
    )
    assert not run.outputs
