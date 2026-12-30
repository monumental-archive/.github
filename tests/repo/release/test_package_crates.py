"""Run the shipped crate build's hash and plan steps on packaged crates.

The Package step leaves in target/package exactly the crates crates.io
receives (#1273, #1310), and the workflow's next two steps read that
directory: `Compute the subject manifest` and `Emit the inventory
plan`. Their `run:` bodies are cut out of
`.github/workflows/build-rust-crate.yml` as shipped and run in order
under `bash -c`, on crates the row wrote, with the real `sha256sum`,
`sed` and `stele`; GITHUB_OUTPUT is a real file the hash step writes
and the test reads back. One row holds the shipped Package step to the
call of its helper, belt/release/package_crates.py, whose own rows are
tests/unit/release/test_package_crates.py's.
"""

import hashlib
import subprocess
from typing import TYPE_CHECKING

from belt import decoded, workflow_yaml
from tests.repo import support as repo_support
from tests.support.workflow_command import read_back

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "build-rust-crate.yml"
VERSION = "1.3.4"
# In name order; edtf-postgres is a pgrx extension, planned like any other.
MEMBERS = ("edtf-cli", "edtf-core", "edtf-postgres")
STEPS = (
    "Compute the subject manifest",
    "Emit the inventory plan (which packages these crates ship)",
)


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


# The job runs the helper the unit rows run (#1384).
def test_the_shipped_step_calls_the_helper() -> None:
    """Nothing but the call is left in the workflow."""
    # Under the belt's Python (#1543).
    assert step_body("Package") == ('python -I "${CANON_PATH:?}" package-crates')


def test_every_packaged_crate_is_hashed_and_planned(
    tmp_path: Path, canon: repo_support.Canon, env: support.Env
) -> None:
    """Each crate in target/package is a subject, and has one document."""
    packaged = tmp_path / "target" / "package"
    packaged.mkdir(parents=True)
    for member in MEMBERS:
        (packaged / f"{member}-{VERSION}.crate").write_text(f"{member} packaged\n")
    # The inventory step reads the policy the release asserts.
    tree = canon(tmp_path / "canon", "slsa/policy.json")
    outputs = tmp_path / "github_output"
    environ = env(
        CANON_PATH=str(tree),
        UNTRUSTED_VERSION=VERSION,
        GITHUB_OUTPUT=str(outputs),
    )
    for name in STEPS:
        subprocess.run(
            ["bash", "-c", step_body(name)], env=environ, cwd=tmp_path, check=True
        )
    subjects = [
        f"{hashlib.sha256(f'{m} packaged\n'.encode()).hexdigest()}  {m}-{VERSION}.crate"
        for m in MEMBERS
    ]
    assert read_back(outputs.read_text()) == [
        ("subjects", "\n".join(subjects)),
        ("leg-subjects", "\n".join(f"crate {s}" for s in subjects)),
    ]
    assert decoded.load_json((tmp_path / "plan" / "plan.json").read_bytes()) == [
        {
            "class": "rust-crate",
            "doc": f"sbom-cargo-{m}-crate",
            "artifact": f"{m}-crate",
            "params": {"cargoPackage": m},
        }
        for m in MEMBERS
    ]
