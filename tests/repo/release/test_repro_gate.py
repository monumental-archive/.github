"""Run publish.yml's repro-gate call on a stub stele and read its argv (#1376).

The comparison is `stele verify repro` in its pre-release form
(stele#401); stele's own suite holds the verdicts. What the canon owns
is the wiring: which classes reach the call, and each class's two
outputs as stele takes them. These rows hold that wiring.

WHAT RUNS. The `run:` body of "Compare the two builds (stele verify
repro)", cut out of `.github/workflows/publish.yml` as shipped, under
bash, with a stub `stele` first on PATH that writes its argv one word
per line, and the contents of each file it was handed.

The verdicts themselves were measured against the real stele v0.25.0
and real artifacts (release-lab v0.28.5, edtf v1.3.5, the canon's
v1.69.3), and the pull request quotes them; these rows need no network
and no binary.
"""

import os
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import decoded, workflow_yaml
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

CANON = repo_support.CANON
WORKFLOW = CANON / ".github" / "workflows" / "publish.yml"
STEP = "Compare the two builds (stele verify repro)"
CRATES = "aa  edtf-core-1.3.5.crate\nbb  edtf-cli-1.3.5.crate"
WASM = "cc  lab-wasm-0.28.5.tgz"

STELE_STUB = """#!/usr/bin/env bash
# Stub `stele`: record argv, and the contents of every <class>=<file>.
printf '%s\\n' "$@" > "${STUB_ARGV}"
for a in "$@"; do
  if [[ ${a} == *=* && -f ${a#*=} ]]; then
    { echo "== ${a}"; cat "${a#*=}"; } >> "${STUB_FILES}"
  fi
done
exit "${STUB_EXIT:-0}"
"""


def step() -> dict[str, object]:
    """Read the step out of the shipped workflow.

    Returns:
        The step, as workflow_yaml reads it.

    """
    document = workflow_yaml.document(WORKFLOW)
    (found,) = [
        s
        for job in workflow_yaml.jobs(document).values()
        for s in workflow_yaml.steps(job)
        if s.get("name") == STEP
    ]
    return found


def step_body() -> str:
    """Read the step's `run:` value.

    Returns:
        The text the runner hands to bash.

    """
    return decoded.as_str(step()["run"], "run")


@dataclass
class Run:
    """What the body did, read back from the stub's files."""

    returncode: int
    stderr: str
    argv: list[str]
    files: str

    def inputs(self) -> list[str]:
        """Name every --first/--rebuild the call received, in order.

        Returns:
            `--first rust-crate=first-rust-crate`-shaped pairs.

        """
        return [
            f"{flag} {value}"
            for flag, value in zip(self.argv, self.argv[1:], strict=False)
            if flag in {"--first", "--rebuild"}
        ]


class RunStep(Protocol):
    """The `run_step` fixture: the step's body, run on a stub stele."""

    def __call__(self, classes: str, *, dry_run: bool = False, **outputs: str) -> Run:
        """Run the body with the guard's class list and each class's outputs."""
        ...


@pytest.fixture
def run_step(tmp_path: Path, env: support.Env, store: standins.Store) -> RunStep:
    """Give a row its runner of the body, in a directory of the row's own.

    Returns:
        The runner. `classes` is the guard's expanded `classes` output,
        `dry_run` the caller's dry-run input, and `outputs` the
        FIRST_/REBUILD_<class> values as the step's env, and STUB_EXIT
        for the stub's status. It returns the status, stderr, the call's
        argv and the files it was given.

    """

    def run(classes: str, *, dry_run: bool = False, **outputs: str) -> Run:
        stubs, work = tmp_path / "bin", tmp_path / "work"
        store.plant(stubs / "stele", STELE_STUB)
        work.mkdir()
        argv, files = tmp_path / "argv", tmp_path / "files"
        environ = {
            **env(),
            "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
            "CANON_PATH": "canon",
            "CLASSES": classes,
            "VERSION": "1.3.5",
            "DRY_RUN": "true" if dry_run else "false",
            "GITHUB_REPOSITORY": "monumental-archive/edtf",
            "STUB_ARGV": str(argv),
            "STUB_FILES": str(files),
            **outputs,
        }
        result = subprocess.run(
            ["bash", "-c", step_body()],
            env=environ,
            capture_output=True,
            text=True,
            cwd=work,
        )
        return Run(
            result.returncode,
            result.stderr,
            argv.read_text().splitlines() if argv.exists() else [],
            files.read_text() if files.exists() else "",
        )

    return run


def test_the_call_is_the_pre_release_form(run_step: RunStep) -> None:
    """--classes is the guard's list; repo, tag and policy are named."""
    run = run_step("rust-crate", FIRST_rust_crate=CRATES, REBUILD_rust_crate=CRATES)
    assert run.returncode == 0, run.stderr
    assert run.argv == [
        "verify",
        "repro",
        "--repo",
        "monumental-archive/edtf",
        "--tag",
        "v1.3.5",
        "--classes",
        "rust-crate",
        "--policy",
        "canon/slsa/policy.json",
        "--rehearsal=false",
        "--first",
        "rust-crate=first-rust-crate",
        "--rebuild",
        "rust-crate=rebuild-rust-crate",
    ]


def test_a_failing_verdict_fails_the_step(run_step: RunStep) -> None:
    """Stele's status is the step's."""
    run = run_step(
        "rust-crate",
        FIRST_rust_crate=CRATES,
        REBUILD_rust_crate=CRATES,
        STUB_EXIT="1",
    )
    assert run.returncode == 1


# Each declared class's outputs, in the shape stele reads.
def test_a_manifest_is_written_to_a_file_whole(run_step: RunStep) -> None:
    """Every line of a file class's manifest reaches stele."""
    run = run_step("rust-crate", FIRST_rust_crate=CRATES, REBUILD_rust_crate=CRATES)
    assert (
        f"== rust-crate=first-rust-crate\n{CRATES}\n"
        f"== rust-crate=rebuild-rust-crate\n{CRATES}\n"
    ) == run.files


def test_a_digest_directory_is_passed_as_it_is(run_step: RunStep) -> None:
    """A registry class's downloads are named, never rewritten."""
    run = run_step(
        "oci-image-crate",
        FIRST_oci_image_crate="oci-a",
        REBUILD_oci_image_crate="oci-b",
    )
    assert run.inputs() == [
        "--first oci-image-crate=oci-a",
        "--rebuild oci-image-crate=oci-b",
    ]
    assert not run.files


def test_only_the_declared_classes_reach_the_call(run_step: RunStep) -> None:
    """A job's output for a class the evidence did not declare stays out."""
    run = run_step(
        "wasm-npm",
        FIRST_wasm_npm=WASM,
        REBUILD_wasm_npm=WASM,
        FIRST_rust_crate=CRATES,
        REBUILD_rust_crate=CRATES,
    )
    assert run.inputs() == [
        "--first wasm-npm=first-wasm-npm",
        "--rebuild wasm-npm=rebuild-wasm-npm",
    ]


def test_an_empty_side_is_not_named(run_step: RunStep) -> None:
    """Stele refuses the class by name; no empty file stands in."""
    run = run_step("rust-crate", FIRST_rust_crate=CRATES, REBUILD_rust_crate="")
    assert run.inputs() == ["--first rust-crate=first-rust-crate"]


def test_every_class_in_the_expanded_list_is_wired(run_step: RunStep) -> None:
    """The lab's real expansion: five classes, ten inputs, in order."""
    classes = "rust-binary,oci-image-crate,wasm-npm,pgrx-extension,pgrx-extension-image"
    outputs = {
        "FIRST_rust_binary": "dd  a.tar.gz",
        "REBUILD_rust_binary": "dd  a.tar.gz",
        "FIRST_oci_image_crate": "oci-a",
        "REBUILD_oci_image_crate": "oci-b",
        "FIRST_wasm_npm": WASM,
        "REBUILD_wasm_npm": WASM,
        "FIRST_pgrx_extension": "ee  b.tar.gz",
        "REBUILD_pgrx_extension": "ee  b.tar.gz",
        "FIRST_pgrx_extension_image": "pgrx-a",
        "REBUILD_pgrx_extension_image": "pgrx-b",
    }
    run = run_step(classes, dry_run=False, **outputs)
    assert run.inputs() == [
        "--first rust-binary=first-rust-binary",
        "--rebuild rust-binary=rebuild-rust-binary",
        "--first oci-image-crate=oci-a",
        "--rebuild oci-image-crate=oci-b",
        "--first wasm-npm=first-wasm-npm",
        "--rebuild wasm-npm=rebuild-wasm-npm",
        "--first pgrx-extension=first-pgrx-extension",
        "--rebuild pgrx-extension=rebuild-pgrx-extension",
        "--first pgrx-extension-image=pgrx-a",
        "--rebuild pgrx-extension-image=pgrx-b",
    ]


# A dry run pushed no image.
def test_a_rehearsal_names_no_digest_directory(run_step: RunStep) -> None:
    """The workflow leaves the registry values empty; stele says so."""
    run = run_step(
        "rust-crate,oci-image",
        dry_run=True,
        FIRST_rust_crate=CRATES,
        REBUILD_rust_crate=CRATES,
        FIRST_oci_image="",
        REBUILD_oci_image="",
    )
    assert "--rehearsal=true" in run.argv
    assert run.inputs() == [
        "--first rust-crate=first-rust-crate",
        "--rebuild rust-crate=rebuild-rust-crate",
    ]


def test_a_rehearsal_of_images_alone_still_calls_stele(run_step: RunStep) -> None:
    """No inputs at all: the call is made, and stele refuses it."""
    run = run_step("oci-image", dry_run=True)
    assert run.returncode == 0, run.stderr
    assert run.inputs() == []
    assert "--rehearsal=true" in run.argv


def test_the_workflow_empties_the_registry_values_on_a_dry_run() -> None:
    """Every digest directory is named only when the run pushed."""
    env = decoded.as_object(step()["env"], "env")
    for var, path in (
        ("oci_image", "oci"),
        ("oci_image_crate", "oci"),
        ("pgrx_extension_image", "pgrx"),
    ):
        for side, suffix in (("FIRST", "a"), ("REBUILD", "b")):
            assert (
                f"${{{{ !inputs.dry-run && '{path}-{suffix}' || '' }}}}"
                == env[f"{side}_{var}"]
            )
