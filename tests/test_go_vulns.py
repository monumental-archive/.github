"""Table tests for `audit:go-vulns`: belt/go_vulns.py, in process (#2191).

Each row plants a git tree of Go modules and, on a PATH of its own,
stub `go`, `govulncheck` and `stele`. They log each call with the
directory it ran in, as a path from the tree's top. `go mod edit
-json` answers the module the planted go.mod declares; govulncheck
writes a scan naming its directory and exits with the status a row
plants beside the go.mod; stele prints the scan it was handed to
stderr and answers PASS, or FAIL with one finding for the subject
RED_SUBJECT names. The real belt/stele_findings.py reads stele's
report. The skip row runs the task's own file, whose guard it is; the
rest call the command's `main` in this process. Each branch's message
is asserted whole.
"""

import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, go_vulns, stele_findings
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

TASK = "audit:go-vulns"
CLEAN = f"{TASK}: stele: PASS\n"
LOG = """\
import json, os, sys
here = os.path.relpath(os.getcwd(), os.environ["TOP"])
with open(os.environ["STUB_LOG"], "a") as log:
    log.write("|".join([os.path.basename(sys.argv[0]), here, *sys.argv[1:]]) + "\\n")
"""
GO = """\
module = ""
for line in open("go.mod"):
    if line.startswith("module "):
        module = line.split()[1]
print(json.dumps({"Module": {"Path": module}, "Go": "1.22"}))
"""
GOVULNCHECK = """\
print(json.dumps({"scanned": here}))
sys.exit(int(open("rc").read()) if os.path.exists("rc") else 0)
"""
STELE = """\
scan = sys.argv[sys.argv.index("--scan") + 1]
print("scan " + open(scan).read().strip(), file=sys.stderr)
subject = sys.argv[sys.argv.index("--subject") + 1]
red = subject == os.environ.get("RED_SUBJECT")
found = [{"subject": subject, "assertion": "undecided", "detail": "GO-1"}]
print(json.dumps({
    "schema": 9,
    "subject": subject,
    "verdict": "FAIL" if red else "PASS",
    "findings": found if red else [],
}))
sys.exit(1 if red else 0)
"""


class Tree:
    """A planted repository with stub tools first on its PATH."""

    def __init__(self, root: Path, bin_dir: Path, *, env: support.Env) -> None:
        """Hold the tree, its tool directory, and its environment."""
        self.dir = root
        self.bin = bin_dir
        self.env = env(root.parent / "home")
        self.log = bin_dir / "log"

    def tool(self, name: str, body: str) -> None:
        """Plant one logging stub on the row's PATH."""
        path = self.bin / name
        path.write_text(f"#!{sys.executable}\n{LOG}{body}")
        path.chmod(0o755)

    def module(self, where: str, path: str, *, status: int = 0) -> None:
        """Plant and track a go.mod declaring `path`, and its scan's status."""
        root = self.dir / where
        root.mkdir(parents=True, exist_ok=True)
        (root / "go.mod").write_text(f"module {path}\n\ngo 1.22\n")
        if status:
            (root / "rc").write_text(str(status))
        add = ["git", "add", "--", f"{where}/go.mod"]
        subprocess.run(add, cwd=self.dir, env=self.env, check=True)

    def calls(self) -> list[list[str]]:
        """Read the stubs' log.

        Returns:
            One `[tool, directory, *arguments]` per call, in order.

        """
        if not self.log.exists():
            return []
        lines = self.log.read_text().splitlines()
        return [line.split("|") for line in lines]


@fixture
def tree(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Tree:
    """Plant a repository with the three stubs, and stand in it.

    Returns:
        The tree; nothing is on its PATH but the row's tools.

    """
    base = Path(str(tmp_path)).resolve()
    root = base / "repo"
    root.mkdir()
    bin_dir = base / "bin"
    bin_dir.mkdir()
    planted = Tree(root, bin_dir, env=env)
    (bin_dir / "git").symlink_to(support.tool("git"))
    for name, value in planted.env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("TOP", str(root))
    monkeypatch.setenv("STUB_LOG", str(planted.log))
    monkeypatch.setenv("ORG_CANON_DIR", str(support.CANON))
    monkeypatch.delenv("RED_SUBJECT", raising=False)
    monkeypatch.chdir(root)
    as_task(TASK)
    subprocess.run(["git", "init", "-q"], cwd=root, env=planted.env, check=True)
    for name, body in (("go", GO), ("govulncheck", GOVULNCHECK), ("stele", STELE)):
        planted.tool(name, body)
    # stele as stele_findings resolved it at import, before PATH had the stub.
    monkeypatch.setattr(stele_findings, "STELE", str(bin_dir / "stele"))
    return planted


def judged(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command in the tree.

    Returns:
        Its status, standard output and standard error.

    """
    status = go_vulns.main([])
    out, err = capfd.readouterr()
    return status, out, err


def scanned(where: str) -> list[str]:
    """Spell govulncheck's logged call in one module.

    Returns:
        The call.

    """
    return ["govulncheck", where, "-json", "./..."]


def asked(where: str) -> list[str]:
    """Spell go's logged call reading one module's path.

    Returns:
        The call.

    """
    return ["go", where, "mod", "edit", "-json"]


def stele(module: str, scan: str) -> list[str]:
    """Spell stele's logged call judging one module's scan.

    Returns:
        The call, with the canon's VEX.

    """
    vex = str(support.CANON / "security" / "vex")
    return [
        "stele",
        ".",
        "assert",
        "advisories",
        "--json",
        "--scan",
        scan,
        "--vex",
        vex,
        "--subject",
        module,
    ]


def scan_of(call: list[str]) -> str:
    """Read the scan's path from stele's logged call.

    Returns:
        The path `--scan` named.

    """
    return call[call.index("--scan") + 1]


def test_every_module_is_judged_in_order(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two modules: each scanned in its directory, judged by path, in git's order."""
    tree.module(".", "example.com/one")
    tree.module("a/b", "example.com/two")
    status, out, err = judged(capfd)
    assert (status, out) == (0, CLEAN * 2), err
    calls = tree.calls()
    first, second = scan_of(calls[2]), scan_of(calls[5])
    assert calls == [
        scanned("a/b"),
        asked("a/b"),
        stele("example.com/two", first),
        scanned("."),
        asked("."),
        stele("example.com/one", second),
    ]
    assert err == 'scan {"scanned": "a/b"}\nscan {"scanned": "."}\n'


def test_the_scan_is_gone_after_the_run(tree: Tree) -> None:
    """The scan is scratch: nothing of it is left once the run ends."""
    tree.module(".", "example.com/one")
    assert go_vulns.main([]) == 0
    assert not Path(scan_of(tree.calls()[-1])).exists()


def test_every_red_module_is_said_with_the_first_status(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An incomplete scan, a clean module, a FAIL: all three judged, both reds said.

    The run is red once, with the first red module's status.
    """
    tree.module(".", "example.com/one")
    tree.module("a/b", "example.com/two", status=3)
    tree.module("c", "example.com/three")
    monkeypatch.setenv("RED_SUBJECT", "example.com/one")
    status, out, err = judged(capfd)
    assert (status, out) == (3, f"{TASK}: stele: PASS\n{TASK}: stele: FAIL\n")
    assert err == (
        f"{TASK}: a/b: govulncheck exited 3 — the scan did not complete\n"
        'scan {"scanned": "c"}\n'
        'scan {"scanned": "."}\n'
        f"{TASK}: example.com/one: undecided: GO-1\n"
    )
    assert [call[:2] for call in tree.calls()] == [
        ["govulncheck", "a/b"],
        ["govulncheck", "c"],
        ["go", "c"],
        ["stele", "."],
        ["govulncheck", "."],
        ["go", "."],
        ["stele", "."],
    ]


def test_an_incomplete_scan_is_red_with_its_status(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The scan exits 3: red on its directory, its status, never judged."""
    tree.module("cmd/tool", "example.com/tool", status=3)
    status, out, err = judged(capfd)
    assert (status, out) == (3, "")
    assert err == (
        f"{TASK}: cmd/tool: govulncheck exited 3 — the scan did not complete\n"
    )
    assert tree.calls() == [scanned("cmd/tool")]


def test_no_go_is_red(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A tracked go.mod with no go on PATH: belt/go_modules.py's red."""
    tree.module(".", "example.com/one")
    (tree.bin / "go").unlink()
    status, out, err = judged(capfd)
    assert (status, out) == (1, "")
    assert err == f"{TASK}: go.mod present but go missing — pin go in mise.toml\n"
    assert tree.calls() == []


def test_no_govulncheck_is_red_naming_the_pin(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """No govulncheck on PATH: red, naming the pin to add, nothing run."""
    tree.module(".", "example.com/one")
    (tree.bin / "govulncheck").unlink()
    status, out, err = judged(capfd)
    assert (status, out) == (1, "")
    assert err == (
        f"{TASK}: govulncheck missing — pin it as a build input:\n"
        '  mise.toml: "go:golang.org/x/vuln/cmd/govulncheck" = "<version>"\n'
    )
    assert tree.calls() == []


def test_no_module_prints_the_skip_line(
    tmp_path: Path, env: support.Env, task_run: support.TaskRunner
) -> None:
    """No tracked go.mod: the task's own guard skips, the scan never runs.

    The selection is the belt's (`belt selections go-modules`, #2295).
    """
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=env())
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=env() | {"ORG_PYTHON": str(support.tool("python3"))} | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stdout) == (
        0,
        f"{TASK}: no go.mod tracked, skipped\n",
    ), done.stderr


@pytest.mark.parametrize(
    ("printed", "refused"),
    [
        pytest.param("[]", "go mod edit -json is not an object", id="no object"),
        pytest.param('{"Go": "1.22"}', "Module is not an object", id="no Module"),
        pytest.param(
            '{"Module": {"Path": 1}}', "Module.Path is not a string", id="no Path"
        ),
    ],
)
def test_a_module_go_cannot_name_is_refused_by_where(
    tree: Tree, printed: str, refused: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """The go.mod as go reads it is decoded, and refused naming what is missing."""
    tree.module(".", "example.com/one")
    tree.tool("go", f"print({printed!r})\n")
    with pytest.raises(decoded.UndecodableError) as caught:
        go_vulns.main([])
    assert str(caught.value) == refused
    capfd.readouterr()


def test_a_go_that_cannot_read_the_go_mod_ends_the_run(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A failing go ends the run: no empty account is decoded as one."""
    tree.module(".", "example.com/one")
    tree.tool("go", "sys.exit(1)\n")
    with pytest.raises(subprocess.CalledProcessError) as failed:
        go_vulns.main([])
    assert failed.value.returncode == 1
    capfd.readouterr()


def test_help_says_what_it_judges(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, then what it judges."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        go_vulns.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[0] == "usage: belt go-vulns [-h]", said[0]
    assert "Judge each Go module's advisories against the canon's VEX" in said
