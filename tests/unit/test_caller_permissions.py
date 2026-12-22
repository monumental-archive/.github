"""Table tests for caller_permissions.py, lint:caller-permissions' command (#1911).

Each row plants a git tree and a stub `stele` on PATH that logs its
arguments, says a line on stderr, prints the row's report and exits
with the row's status, then calls the command's `main` in this
process, as the launcher ends it, and asserts the exit status and
every line printed: the skip when the tree tracks no workflow and when
its one workflow is untracked (#2706), stele never run; a pass, stele
called once on the canon tree the package sits in (belt/tree.py's
`ROOT`) however many workflows; stele missing, and stele's FAIL with
its findings, each a refusal; and a call with an argument.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import functools
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from belt import caller_permissions, findings, launcher, stele_findings
from belt.tree import ROOT
from tests.support import shared as support

# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:caller-permissions"
# The canon tree the package sits in: the call names it, and the stub
# stele reads no policy.
CANON = str(ROOT)
STUB = """\
import os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write("\\t".join(sys.argv[1:]) + "\\n")
print("stub stele: walking", file=sys.stderr)
with open(os.environ["STUB_DOC"]) as doc:
    sys.stdout.write(doc.read())
sys.exit(int(os.environ["STUB_RC"]))
"""
PASS: dict[str, object] = {
    "schema": stele_findings.SCHEMA,
    "target": "assert permissions",
    "subject": ".",
    "verdict": "PASS",
    "findings": [],
}
FAIL: dict[str, object] = {
    "schema": stele_findings.SCHEMA,
    "target": "assert permissions",
    "subject": ".",
    "verdict": "FAIL",
    "findings": [
        {
            "subject": ".github/workflows/release.yml",
            "assertion": "caller-grant",
            "expected": "id-token: write",
            "actual": "absent",
        }
    ],
}
FIX = [
    "lint:caller-permissions: see above — grant what the pinned canon's",
    "  callee jobs ask for, at the caller's uses: job (#358 seam 2).",
]


class Planted:
    """A planted git tree, and a stub stele first on PATH."""

    def __init__(
        self,
        tmp_path: Path,
        request: pytest.FixtureRequest,
        *,
        env: support.Env,
    ) -> None:
        """Plant an empty tree and the stub, which answers PASS."""
        self.make_env = env
        self.tree = tmp_path
        self.bin = Path(tempfile.mkdtemp())
        request.addfinalizer(functools.partial(shutil.rmtree, self.bin))
        stele = self.bin / "stele"
        stele.write_text(f"#!{sys.executable}\n{STUB}")
        stele.chmod(0o755)
        self.log = self.bin / "log"
        self.doc = self.bin / "doc.json"
        base = self.make_env(
            MISE_TASK_NAME=TASK,
            ORG_FINDINGS="",
            STUB_LOG=str(self.log),
            STUB_DOC=str(self.doc),
        )
        self.env = base | {"PATH": f"{self.bin}:{base.get('PATH', '')}"}
        self.answer(PASS, 0)
        self.git("init", "-q")

    def answer(self, doc: dict[str, object], status: int) -> None:
        """Set what the stub prints and exits with."""
        self.doc.write_text(json.dumps(doc))
        self.env["STUB_RC"] = str(status)

    def git(self, *args: str) -> None:
        """Run git in the planted tree."""
        subprocess.run(
            ["git", *args],
            cwd=self.tree,
            env=self.env,
            capture_output=True,
            check=True,
        )

    def plant(self, name: str, *, track: bool = True) -> str:
        """Write one workflow, tracked unless asked otherwise.

        Returns:
            Its path from the tree's top.

        """
        rel = f".github/workflows/{name}"
        path = self.tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("on: push\n")
        if track:
            self.git("add", "--", rel)
        return rel

    def logged(self) -> list[str]:
        """Read the stub's argument log.

        Returns:
            One line per call, its arguments tab-joined.

        """
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()

    def enter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Stand in the planted tree as the task's main meets it."""
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)


def run(capfd: pytest.CaptureFixture[str]) -> tuple[int, list[str], list[str]]:
    """Run the command in the working directory, as the launcher ends it.

    Returns:
        The status, then stdout's and stderr's lines.

    """
    status = launcher.ended(lambda: caller_permissions.main([]))
    out, err = capfd.readouterr()
    return status, out.splitlines(), err.splitlines()


@pytest.fixture
def planted(
    tmp_path: Path,
    request: pytest.FixtureRequest,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> Planted:
    """Give each row its own Planted, stood in as the task.

    Returns:
        The row's Planted.

    """
    state = Planted(tmp_path, request, env=env)
    state.enter(monkeypatch)
    return state


CALL = "\t".join([
    "assert",
    "permissions",
    "--json",
    "--policy",
    f"{CANON}/slsa/policy.json",
    "--tree",
    CANON,
    "--callers",
    ".",
])
SKIPPED = ["lint:caller-permissions: no workflows, skipped"]


def no_stele(bin_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Put on PATH only git, which the selection runs: no stele."""
    bin_dir.mkdir()
    (bin_dir / "git").symlink_to(support.tool("git"))
    monkeypatch.setenv("PATH", str(bin_dir))


def test_no_workflows_is_skipped_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No tracked workflow: the command says it skipped, stele never runs (#2706)."""
    assert caller_permissions.main([]) == 0
    assert capfd.readouterr() == ("\n".join([*SKIPPED, ""]), "")
    assert planted.logged() == []


def test_an_untracked_workflow_is_no_workflow(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow git does not track: still skipped, stele never runs (#2706)."""
    planted.plant("ci.yml", track=False)
    assert run(capfd) == (0, SKIPPED, [])
    assert planted.logged() == []


def test_stele_missing_is_refused(
    planted: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No stele on PATH: a refusal by name, nothing run."""
    planted.plant("ci.yml")
    no_stele(planted.tree / "bin", monkeypatch)
    with pytest.raises(findings.RefusedError) as refused:
        caller_permissions.main([])
    error = refused.value
    assert (str(error), error.subject, error.detail, error.status) == (
        "stele missing from the belt",
        "stele assert permissions",
        (),
        1,
    )
    assert planted.logged() == []


def test_stele_missing_is_red_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The launcher writes it, under the task's name, with no fix for a grant."""
    planted.plant("ci.yml")
    no_stele(planted.tree / "bin", monkeypatch)
    expected = [
        "lint:caller-permissions: stele assert permissions: stele missing from the belt"
    ]
    assert run(capfd) == (1, [], expected)


def test_a_short_grant_is_red_with_the_fix(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A FAIL from stele: its findings, its verdict, then the fix."""
    planted.plant("ci.yml")
    planted.answer(FAIL, 1)
    planted.enter(monkeypatch)
    expected = [
        "stub stele: walking",
        "lint:caller-permissions: .github/workflows/release.yml: caller-grant",
        "  expected: id-token: write",
        "  actual: absent",
        *FIX,
    ]
    assert run(capfd) == (1, ["lint:caller-permissions: stele: FAIL"], expected)
    assert planted.logged() == [CALL]


def test_a_pass_is_quiet(planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
    """A PASS from stele: its report alone, exit 0."""
    planted.plant("ci.yml")
    assert run(capfd) == (
        0,
        ["lint:caller-permissions: stele: PASS"],
        ["stub stele: walking"],
    )
    assert planted.logged() == [CALL]


def test_every_workflow_is_one_call(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two workflows: one call, judging the tree's callers."""
    planted.plant("ci.yml")
    planted.plant("release.yml")
    status, out, _err = run(capfd)
    assert (status, out) == (0, ["lint:caller-permissions: stele: PASS"])
    assert planted.logged() == [CALL]


def test_help_says_what_it_judges(capfd: pytest.CaptureFixture[str]) -> None:
    """`--help`: the usage and what the command judges, exit 0."""
    with pytest.raises(SystemExit) as ended:
        caller_permissions.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    lines = out.splitlines()
    assert lines[0] == "usage: belt caller-permissions [-h]"
    assert "Judge every caller's grant against its callee's requirement" in lines


def test_an_argument_is_a_usage_error(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """An argument: argparse's exit 2, its usage and error; stele never runs.

    The canon is the package's own tree, so nothing is handed one (#2681).
    """
    with pytest.raises(SystemExit) as ended:
        caller_permissions.main(["x"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt caller-permissions [-h]",
        "belt caller-permissions: error: unrecognized arguments: x",
    ]
    assert planted.logged() == []
