"""Rows for the release steps #1660 moved out of their workflows.

Routing each step's workflow commands through the canon's writer grew
its `run:` block past the ceiling (#1352), and the one permitted
response moved the block into a canon script the step runs:

- release/pgrx/tag-version.sh: a tag whose version disagrees with the
  crate's manifest (or the workspace's) is refused by name;
- release/pgrx/build-in-container.sh and upgrade-previous.sh: the
  container runs, with the canon's release/pgrx and the writer mounted
  and named.

Each row runs the script itself, by its path, with stub tools first on
PATH that record what they were given.
"""

import os
import subprocess
from pathlib import Path

from belt.testing.typed_pytest import fixture
from tests import support

HERE = support.RELEASE
CANON = HERE.parent
PGRX = (CANON / "release" / "pgrx").resolve()
WRITERS = (CANON / "mise").resolve()

# A stub that appends its argv, one argument per line and a blank line
# after, to $STUB_LOG, reads and drops its stdin, and exits 0.
RECORDER = """#!/usr/bin/env bash
{ printf '%s\\n' "$(basename "$0")" "$@"; echo; } >> "${STUB_LOG}"
cat > /dev/null || true
"""


def strings(*items: str) -> list[str]:
    """List the given strings, typed as strings for the assertions.

    Returns:
        The strings, in order.

    """
    return list(items)


class Script:
    """A scratch directory, stub tools, and the script run in it."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Make the scratch directory and its stub bin."""
        self.make_env = env
        self.root = Path(str(tmp_path))
        self.work = self.root / "work"
        self.work.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "stub.log"
        self.log.write_text("")

    def stub(self, name: str, body: str = RECORDER) -> None:
        """Put a stub tool first on PATH."""
        path = self.bin / name
        path.write_text(body)
        path.chmod(0o755)

    def run_script(self, script: Path, **env: str) -> subprocess.CompletedProcess[str]:
        """Run a script by its path in the scratch work directory.

        Returns:
            The finished process.

        """
        full = self.make_env(
            self.root / "home",
            PATH=f"{self.bin}:{os.environ['PATH']}",
            STUB_LOG=str(self.log),
            **env,
        )
        return subprocess.run(
            ["bash", str(script)],
            cwd=self.work,
            env=full,
            stdin=subprocess.DEVNULL,
            timeout=60,
            capture_output=True,
            text=True,
        )

    def calls(self) -> list[list[str]]:
        """Read the stubs' recorded calls.

        Returns:
            One argv per call, the tool's name first.

        """
        text = self.log.read_text()
        return [block.split("\n") for block in text.split("\n\n") if block.strip()]


@fixture
def script_state(tmp_path: Path, env: support.Env) -> Script:
    """Give each row its own Script.

    Returns:
        The row's Script.

    """
    return Script(tmp_path, env=env)


SCRIPT = PGRX / "tag-version.sh"


class TagVersion(Script):
    """release/pgrx/tag-version.sh."""

    def plant(self, crate: str, workspace: str | None = None) -> None:
        """Write the crate's manifest, and the workspace's when given."""
        (self.work / "ext").mkdir()
        (self.work / "ext" / "Cargo.toml").write_text(crate)
        if workspace is not None:
            (self.work / "Cargo.toml").write_text(workspace)


@fixture
def tag_version(tmp_path: Path, env: support.Env) -> TagVersion:
    """Give each row its own TagVersion.

    Returns:
        The row's TagVersion.

    """
    return TagVersion(tmp_path, env=env)


def test_the_manifests_version_passes(tag_version: TagVersion) -> None:
    """The tag and the manifest agree: nothing printed, exit 0."""
    tag_version.plant('[package]\nname = "ext"\nversion = "1.2.3"\n')
    done = tag_version.run_script(
        SCRIPT, UNTRUSTED_VERSION="1.2.3", UNTRUSTED_CRATE_DIR="ext"
    )
    assert (done.returncode, done.stdout) == (0, ""), done.stderr


def test_another_version_is_refused_by_name(tag_version: TagVersion) -> None:
    """Both versions in the one error command."""
    tag_version.plant('[package]\nname = "ext"\nversion = "1.2.3"\n')
    done = tag_version.run_script(
        SCRIPT, UNTRUSTED_VERSION="1.2.4", UNTRUSTED_CRATE_DIR="ext"
    )
    assert (done.returncode, done.stderr) == (
        1,
        "::error::tag-version.sh: tag says 1.2.4, manifest says 1.2.3\n",
    )


def test_a_workspace_version_is_read_from_the_workspace(
    tag_version: TagVersion,
) -> None:
    """`version.workspace = true` reads the workspace's version."""
    tag_version.plant(
        '[package]\nname = "ext"\nversion.workspace = true\n',
        '[workspace.package]\nversion = "2.0.0"\n',
    )
    done = tag_version.run_script(
        SCRIPT, UNTRUSTED_VERSION="2.0.0", UNTRUSTED_CRATE_DIR="ext"
    )
    assert (done.returncode, done.stdout) == (0, ""), done.stderr


class Containers(Script):
    """release/pgrx/build-in-container.sh and upgrade-previous.sh."""

    def fetcher(self, prev: str) -> str:
        """Write a stand-in for ORG_PYTHON that prints the previous version.

        Returns:
            Its path.

        """
        path = self.bin / "python"
        path.write_text(f"#!/usr/bin/env bash\nprintf '%s' '{prev}'\n")
        path.chmod(0o755)
        return str(path)

    def upgrade(self, prev: str) -> subprocess.CompletedProcess[str]:
        """Run the upgrade with a previous release of `prev`.

        Returns:
            The finished process.

        """
        self.stub("docker")
        return self.run_script(
            PGRX / "upgrade-previous.sh",
            ORG_PYTHON=self.fetcher(prev),
            ORG_CANON_DIR=str(support.CANON),
            GITHUB_REPOSITORY="o/r",
            UNTRUSTED_VERSION="1.1.0",
            UNTRUSTED_CRATE_DIR="crates/edtf-pg",
            PG="16",
            ARCH="amd64",
            SMOKE_IMAGE="postgres:16@sha256:smoke",
        )


@fixture
def containers(tmp_path: Path, env: support.Env) -> Containers:
    """Give each row its own Containers.

    Returns:
        The row's Containers.

    """
    return Containers(tmp_path, env=env)


def mounts(argv: list[str]) -> None:
    """Hold one docker run to the canon's mounts and the writer's name."""
    assert f"{PGRX}:/pgrx:ro" in argv
    assert f"{WRITERS}/findings.sh:/opt/org/findings.sh:ro" in argv
    assert f"{WRITERS}/workflow-command.sh:/opt/org/workflow-command.sh:ro" in argv
    assert f"{WRITERS}/tracked.sh:/opt/org/tracked.sh:ro" in argv
    assert "ORG_FINDINGS_WRITER=/opt/org/findings.sh" in argv


# The cargo-auditable mise installed on the runner (#2710): a stand-in
# `mise` that answers `which` with a planted path, and one that fails as
# mise does for a tool that is not installed.
AUDITABLE = "/planted/installs/cargo-auditable/0.7.8/cargo-auditable"
MISE_WHICH = f"""#!/usr/bin/env bash
[[ "$*" == "which cargo-auditable" ]] || exit 2
printf '%s\\n' '{AUDITABLE}'
"""
MISE_FAILS = """#!/usr/bin/env bash
echo "mise ERROR cargo-auditable is not a mise bin" >&2
exit 1
"""


def build(containers: Containers, env: support.Env) -> subprocess.CompletedProcess[str]:
    """Run the build step in a one-commit checkout.

    Returns:
        The finished process.

    """
    containers.stub("docker")
    subprocess.run(["git", "init", "-q"], cwd=containers.work, check=True, env=env())
    subprocess.run(
        ["git", "commit", "-q", "--allow-empty", "-m", "c"],
        cwd=containers.work,
        check=True,
        env=env(),
    )
    return containers.run_script(
        PGRX / "build-in-container.sh",
        BUILD_IMAGE="postgres:17@sha256:planted",
        UNTRUSTED_VERSION="1.2.3",
        UNTRUSTED_CRATE_DIR="ext",
    )


def test_the_build_mounts_the_canon_and_the_writer(
    containers: Containers, env: support.Env
) -> None:
    """One docker run, build-root.sh in the build image, cargo-auditable on PATH."""
    containers.stub("mise", MISE_WHICH)
    done = build(containers, env)
    assert done.returncode == 0, done.stderr
    (argv,) = containers.calls()
    assert argv[:3] == strings("docker", "run", "--rm")
    mounts(argv)
    assert f"{AUDITABLE}:/usr/local/bin/cargo-auditable:ro" in argv
    assert "VERSION=1.2.3" in argv
    assert argv[-4:] == strings(
        "postgres:17@sha256:planted", "bash", "/pgrx/build-root.sh", "/pgrx/build.sh"
    )


def test_no_installed_cargo_auditable_runs_no_container(
    containers: Containers, env: support.Env
) -> None:
    """No binary for mise to name: its words, a red step, no docker."""
    containers.stub("mise", MISE_FAILS)
    done = build(containers, env)
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr == "mise ERROR cargo-auditable is not a mise bin\n"
    none: list[list[str]] = []
    assert containers.calls() == none


def test_the_upgrade_runs_and_says_so(containers: Containers) -> None:
    """The upgrade container, then one notice naming both versions."""
    done = containers.upgrade("1.0.0")
    assert done.returncode == 0, done.stderr
    (argv,) = containers.calls()
    mounts(argv)
    assert "NAME=edtf_pg" in argv
    assert "PREV=1.0.0" in argv
    assert argv[-3:] == strings("postgres:16@sha256:smoke", "bash", "/pgrx/upgrade.sh")
    assert done.stdout == "::notice::pg16/amd64: 1.0.0 -> 1.1.0 upgrade executed\n"


def test_no_previous_release_skips_clean(containers: Containers) -> None:
    """No version fetched: no container, nothing printed, exit 0."""
    done = containers.upgrade("")
    assert (done.returncode, done.stdout) == (0, ""), done.stderr
    none: list[list[str]] = []
    assert containers.calls() == none
