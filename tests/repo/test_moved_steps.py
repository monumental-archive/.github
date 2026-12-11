"""Rows for the steps #1660 moved out of source-attest.

Routing each step's workflow commands through the canon's writer grew
its `run:` block past the ceiling (#1352), and the one permitted
response moved the block into a canon script the step runs:

- .github/actions/source-attest/resolve.sh: the stage guard, the canon
  tree and its ref, and the environment the later steps read.

Each row runs the script itself, by its path, in a scratch tree. The
attest step's chain.sh (#1934) is one command again (#2191), so its
rows lift the step's `run:` from action.yml and run that, with mise
stubbed to answer where the belt's stele and cosign are (#2367).
"""

import os
import subprocess
from pathlib import Path

import pytest

from belt import decoded, workflow_yaml
from tests.repo import support as repo_support
from tests.support import shared as support

HERE = repo_support.MISE
CANON = HERE.parent


def run(
    script: Path, cwd: Path, *args: str, make_env: support.Env, **env: str
) -> subprocess.CompletedProcess[str]:
    """Run a script by its path, with its arguments.

    Returns:
        The finished process.

    """
    return subprocess.run(
        ["bash", str(script), *args],
        cwd=cwd,
        env=make_env(**env),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )


def plant(root: Path, *, policy: bool = True, canon: repo_support.Canon) -> Path:
    """Plant a canon tree with the action, the writer and the policy.

    Returns:
        The script's path in the tree.

    """
    canon(root, ".github/actions/source-attest", "slsa/verify-policy.json")
    if not policy:
        (root / "slsa" / "verify-policy.json").unlink()
    return root / ".github" / "actions" / "source-attest" / "resolve.sh"


class SourceAttestResolve:
    """.github/actions/source-attest/resolve.sh, in a planted canon tree."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Make a scratch directory, a runner temp and a GITHUB_ENV."""
        self.make_env = env
        self.tmp = Path(os.path.realpath(str(tmp_path)))
        self.runner = self.tmp / "runner"
        self.runner.mkdir()
        self.github_env = self.tmp / "github-env"
        self.github_env.write_text("")

    def resolve(
        self, script: Path, stage: str, repo: str = "someone/consumer"
    ) -> subprocess.CompletedProcess[str]:
        """Run the guard.

        Returns:
            The finished process.

        """
        return run(
            script,
            self.tmp,
            SA_STAGE=stage,
            GITHUB_REPOSITORY=repo,
            GITHUB_SHA="c" * 40,
            RUNNER_TEMP=str(self.runner),
            GITHUB_ENV=str(self.github_env),
            make_env=self.make_env,
        )


@pytest.fixture
def source_attest_resolve(tmp_path: Path, env: support.Env) -> SourceAttestResolve:
    """Give each row its own SourceAttestResolve.

    Returns:
        The row's SourceAttestResolve.

    """
    return SourceAttestResolve(tmp_path, env=env)


def test_an_actions_path_names_the_pinned_ref(
    source_attest_resolve: SourceAttestResolve, canon: repo_support.Canon
) -> None:
    """The ref is the path segment the caller pinned; the env is written."""
    root = (
        source_attest_resolve.tmp
        / "_actions"
        / "monumental-archive"
        / ".github"
        / "v1.2.3"
    )
    done = source_attest_resolve.resolve(plant(root, canon=canon), "claims")
    assert done.returncode == 0, done.stdout + done.stderr
    assert source_attest_resolve.github_env.read_text() == (
        f"SA_WORK={source_attest_resolve.runner}/source-attest\n"
        f"SA_CANON_ROOT={root}\n"
        "SA_CANON_REF=v1.2.3\n"
        "SA_ISSUER=https://token.actions.githubusercontent.com\n"
    )


def test_another_stage_is_refused_by_name(
    source_attest_resolve: SourceAttestResolve, canon: repo_support.Canon
) -> None:
    """Only claims and attest are stages."""
    root = (
        source_attest_resolve.tmp
        / "_actions"
        / "monumental-archive"
        / ".github"
        / "v1.2.3"
    )
    done = source_attest_resolve.resolve(plant(root, canon=canon), "sign")
    assert (done.returncode, done.stderr) == (
        1,
        (
            "::error::resolve.sh: source-attest stage must be 'claims' or"
            " 'attest', got 'sign' (#240)\n"
        ),
    )


def test_off_an_actions_path_in_another_repository_is_refused(
    source_attest_resolve: SourceAttestResolve, canon: repo_support.Canon
) -> None:
    """Not an _actions path and not the canon calling itself."""
    root = source_attest_resolve.tmp / "elsewhere"
    done = source_attest_resolve.resolve(plant(root, canon=canon), "attest")
    assert done.returncode == 1
    assert done.stderr == (
        f"::error::resolve.sh: source-attest resolved to '{root}' in"
        " someone/consumer — not an _actions path and not a canon self-call\n"
    )


def test_the_canon_calling_itself_names_the_running_commit(
    source_attest_resolve: SourceAttestResolve, canon: repo_support.Canon
) -> None:
    """Off an _actions path in the canon: the ref is GITHUB_SHA."""
    root = source_attest_resolve.tmp / "checkout"
    done = source_attest_resolve.resolve(
        plant(root, canon=canon), "claims", "monumental-archive/.github"
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"SA_CANON_REF={'c' * 40}\n" in source_attest_resolve.github_env.read_text()


def test_a_tree_without_the_policy_is_refused(
    source_attest_resolve: SourceAttestResolve, canon: repo_support.Canon
) -> None:
    """No slsa/verify-policy.json: not a canon tree to attest with."""
    root = (
        source_attest_resolve.tmp
        / "_actions"
        / "monumental-archive"
        / ".github"
        / "v1.2.3"
    )
    done = source_attest_resolve.resolve(
        plant(root, policy=False, canon=canon), "claims"
    )
    assert done.returncode == 1
    assert done.stderr == (
        f"::error::resolve.sh: resolved canon tree at '{root}' has no"
        " slsa/verify-policy.json\n"
    )


# A stub that appends its argv, one argument per line and a blank line
# after, to $STUB_LOG, and exits 0.
RECORDER = """#!/usr/bin/env bash
{ printf '%s\\n' "$(basename "$0")" "$@"; echo; } >> "${STUB_LOG}"
"""
# A stub mise whose `which <tool>` names $STUB_TOOLS/<tool>/<tool>, or
# refuses as mise does when the belt has no such tool installed.
MISE = """#!/usr/bin/env bash
[[ $1 == which && -x ${STUB_TOOLS}/$2/$2 ]] || {
  echo "mise ERROR $2 is not a mise bin" >&2
  exit 1
}
echo "${STUB_TOOLS}/$2/$2"
"""
EMIT = "Emit the chain links and push the ledger"


def emit_step() -> str:
    """Read the attest stage's emit step from the action.

    Returns:
        The step's `run:` value, as the runner's bash receives it.

    """
    action = workflow_yaml.document(
        CANON / ".github" / "actions" / "source-attest" / "action.yml"
    )
    (run,) = [
        s["run"]
        for s in workflow_yaml.steps(decoded.as_object(action["runs"], "runs"))
        if s.get("name") == EMIT
    ]
    return decoded.as_str(run, "run")


class SourceAttestChain:
    """The attest step's emit command, run with mise and stele stubbed."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Make the work directory, the stub bin, the tools and the log."""
        self.make_env = env
        self.tmp = Path(os.path.realpath(str(tmp_path)))
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.tools = self.tmp / "tools"
        self.log = self.tmp / "stub.log"
        self.log.write_text("")
        (self.bin / "mise").write_text(MISE)
        (self.bin / "mise").chmod(0o755)
        for name in ("stele", "cosign"):
            self.tool(name, RECORDER)

    def tool(self, name: str, text: str) -> Path:
        """Install a stub as the belt's tool, where mise names it.

        Returns:
            The stub's path.

        """
        path = self.tools / name / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)
        return path

    def chain(self, genesis: str) -> subprocess.CompletedProcess[str]:
        """Run the lifted step, the stub mise first on PATH.

        Returns:
            The finished process.

        """
        # The step's PATH holds no belt bash, so it is named by its path.
        return subprocess.run(
            [support.tool("bash"), "-c", emit_step()],
            cwd=self.work,
            env=self.make_env(
                self.tmp / "home",
                PATH=f"{self.bin}:/usr/bin:/bin",
                STUB_LOG=str(self.log),
                STUB_TOOLS=str(self.tools),
                SA_ACTOR="someone",
                SA_ACTOR_ID="42",
                SA_GENESIS=genesis,
                SA_CANON_ROOT=str(self.tmp / "canon"),
                SA_CANON_REF="v1.2.3",
                SA_WORK=str(self.tmp / "sa"),
                SA_REMOTE_URL="file:///remote",
                GITHUB_REPOSITORY="someone/consumer",
                GITHUB_SHA="c" * 40,
            ),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls(self) -> list[list[str]]:
        """Read the stub's recorded calls.

        Returns:
            One argv per call, the tool's name first.

        """
        text = self.log.read_text()
        return [block.split("\n") for block in text.split("\n\n") if block.strip()]


@pytest.fixture
def source_attest_chain(tmp_path: Path, env: support.Env) -> SourceAttestChain:
    """Give each row its own SourceAttestChain.

    Returns:
        The row's SourceAttestChain.

    """
    return SourceAttestChain(tmp_path, env=env)


def test_the_chain_is_emitted_against_the_canon_policy(
    source_attest_chain: SourceAttestChain,
) -> None:
    """Stele emit chain, with the tree's policy and the seam's remote."""
    done = source_attest_chain.chain("false")
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    tmp = source_attest_chain.tmp
    policy = "monumental-archive/.github/blob/v1.2.3/slsa/verify-policy.json"
    expected = [
        "stele",
        "emit",
        "chain",
        "--policy",
        f"{tmp}/canon/slsa/verify-policy.json",
        "--repo",
        "someone/consumer",
        "--clone",
        "file:///remote",
        "--committer",
        "source-attest <source-attest@monumental-archive.github.io>",
        "--rev",
        "c" * 40,
        "--claims",
        f"{tmp}/sa/claims.json",
        "--actor",
        "someone",
        "--actor-id",
        "42",
        "--machinery-digest",
        "v1.2.3",
        "--policy-uri",
        f"https://github.com/{policy}",
        "--genesis=false",
    ]
    assert source_attest_chain.calls() == [expected]


def test_genesis_founds_a_chain(source_attest_chain: SourceAttestChain) -> None:
    """SA_GENESIS=true is handed to stele's own flag, which founds one."""
    done = source_attest_chain.chain("true")
    assert done.returncode == 0, done.stderr
    assert source_attest_chain.calls()[0][-1] == "--genesis=true"


def test_a_failing_emit_fails_the_step(source_attest_chain: SourceAttestChain) -> None:
    """Stele's refusal is the step's: its status, nothing after it."""
    source_attest_chain.tool("stele", "#!/usr/bin/env bash\necho refused >&2\nexit 3\n")
    done = source_attest_chain.chain("false")
    assert (done.returncode, done.stderr) == (3, "refused\n")


def test_stele_runs_with_the_belt_cosign_first(
    source_attest_chain: SourceAttestChain,
) -> None:
    """The cosign stele finds is the one mise names, not the runner's."""
    source_attest_chain.tool(
        "stele", '#!/usr/bin/env bash\ncommand -v cosign >> "${STUB_LOG}"\n'
    )
    done = source_attest_chain.chain("false")
    assert (done.returncode, done.stderr) == (0, "")
    cosign = source_attest_chain.tools / "cosign" / "cosign"
    assert source_attest_chain.log.read_text() == f"{cosign}\n"


@pytest.mark.parametrize("name", ["stele", "cosign"])
def test_a_tool_mise_cannot_name_fails_the_step(
    source_attest_chain: SourceAttestChain, name: str
) -> None:
    """Planted: a belt tool mise cannot name ends the step before stele runs."""
    (source_attest_chain.tools / name / name).unlink()
    done = source_attest_chain.chain("false")
    assert (done.returncode, done.stderr) == (
        1,
        f"mise ERROR {name} is not a mise bin\n",
    )
    assert source_attest_chain.calls() == []
