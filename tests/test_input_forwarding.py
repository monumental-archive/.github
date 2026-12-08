"""Table tests for lint:input-forwarding and belt/input_forwarding.py (#305).

The walk was mise/input-forwarding.sh's awk program, and no row held
it. Each row here plants workflows and calls the command's `main` in
this process, asserting the status and every line it prints: both
skips, a clean tree, an unmarked declaration (excused by a file-level
default, or by nothing calling its workflow), an unforwarded universal
input and secret, a secret forwarded by name, `secrets: inherit` (which
forwards no input), a discretionary marker, a marker on a later line
of its declaration, the end of a declaration at a sibling key or a
sibling trigger, blank lines, a job named `workflow_call`, a workflow
that is not UTF-8, an unreadable file, alone and before readable ones
it does not hide, and the help. Two rows run the
task's own file in a tracked tree: the skip, and a red end to end.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import input_forwarding
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:input-forwarding"
OK = f"{TASK}: every universal input is forwarded at every local call site"
WF = ".github/workflows"
JOBS = "jobs:\n  x:\n    runs-on: ubuntu-26.04\n    steps:\n      - run: true\n"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def callee(inputs: str = "", secrets: str = "", head: str = "") -> str:
    """Render a reusable workflow declaring inputs and secrets.

    Returns:
        The YAML text.

    """
    text = f"{head}on:\n  workflow_call:\n"
    if inputs:
        text += f"    inputs:\n{inputs}"
    if secrets:
        text += f"    secrets:\n{secrets}"
    return text + JOBS


def caller(job: str = "call", name: str = "callee.yml", block: str = "") -> str:
    """Render a workflow whose one job calls a local reusable workflow.

    Returns:
        The YAML text.

    """
    return f"on: push\njobs:\n  {job}:\n    uses: ./{WF}/{name}\n{block}"


UNIVERSAL_A = "      a: # forwarding: universal\n        type: string\n"
UNIVERSAL_T = "      t: # forwarding: universal\n        required: false\n"


class Tree:
    """Planted workflows; the walk's verdict on them."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        capfd: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Stand in an empty tree."""
        self.tree = tmp_path
        self.capfd = capfd
        monkeypatch.chdir(tmp_path)

    def plant(self, files: dict[str, str]) -> list[str]:
        """Write workflows under .github/workflows/.

        Returns:
            Their paths from the tree's top, as the selection names them.

        """
        names: list[str] = []
        for name, text in files.items():
            path = self.tree / WF / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            names.append(f"{WF}/{name}")
        return names

    def walk(self, files: dict[str, str]) -> tuple[int, list[str], list[str]]:
        """Run the command on the planted workflows.

        Returns:
            The status, then stdout's and stderr's lines.

        """
        status = input_forwarding.main(self.plant(files))
        out, err = self.capfd.readouterr()
        return status, out.splitlines(), err.splitlines()


@fixture
def tree(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> Tree:
    """Give each row its own Tree.

    Returns:
        The row's Tree.

    """
    return Tree(tmp_path, capfd=capfd, monkeypatch=monkeypatch)


def unforwarded(file: str, job: str, kind: str, name: str, of: str) -> str:
    """Build the finding for one missing forward.

    Returns:
        Its line.

    """
    return (
        f"{TASK}: {WF}/{file}:{job}: does not forward universal {kind} {name} of {of}"
    )


def test_no_workflows_is_skipped_by_name(tree: Tree) -> None:
    """The selection found nothing."""
    assert tree.walk({}) == (0, [f"{TASK}: no workflows, skipped"], [])


def test_no_local_caller_is_skipped_by_name(tree: Tree) -> None:
    """Workflows, none of them calling a local reusable workflow."""
    files = {"callee.yml": callee("      a:\n"), "ci.yml": "on: push\n" + JOBS}
    none: list[str] = []
    want = (0, [f"{TASK}: no local reusable-workflow callers, skipped"], none)
    assert tree.walk(files) == want


@pytest.mark.parametrize(
    "files",
    [
        pytest.param(
            {
                "callee.yml": callee(UNIVERSAL_A),
                "caller.yml": caller(block="    with: # note: x\n      a: x\n"),
            },
            id="forwarded",
        ),
        pytest.param(
            {
                "callee.yml": callee(secrets=UNIVERSAL_T),
                "caller.yml": caller(block="    secrets: inherit\n"),
            },
            id="secrets inherited",
        ),
        pytest.param(
            {
                "callee.yml": callee(
                    "      a: # forwarding: discretionary — caller's choice\n"
                ),
                "caller.yml": caller(),
            },
            id="discretionary",
        ),
        pytest.param(
            {
                "callee.yml": callee(
                    "      a:\n", head="# forwarding-default: discretionary\n"
                ),
                "caller.yml": caller(),
            },
            id="file-level default",
        ),
        pytest.param(
            {
                "callee.yml": callee(UNIVERSAL_A),
                "other.yml": callee("      b:\n"),
                "caller.yml": caller(block="    with:\n      a: x\n"),
            },
            id="unmarked but never called",
        ),
        pytest.param(
            {
                "callee.yml": callee(
                    "      a:\n        description: x # forwarding: discretionary\n"
                ),
                "caller.yml": caller(),
            },
            id="marker on a later line",
        ),
        pytest.param(
            {
                "callee.yml": callee(secrets=UNIVERSAL_T),
                "caller.yml": caller(block="    secrets:\n      t: x\n"),
            },
            id="secret forwarded by name",
        ),
        pytest.param(
            {
                "callee.yml": callee(UNIVERSAL_A).replace(
                    "jobs:", "  workflow_dispatch:\n    inputs:\n      d:\njobs:"
                ),
                "caller.yml": caller(block="    with:\n      a: x\n"),
            },
            id="a sibling trigger's inputs are not the call's",
        ),
    ],
)
def test_a_clean_tree_passes(files: dict[str, str], tree: Tree) -> None:
    """Every universal key forwarded, every called declaration marked."""
    assert tree.walk(files) == (0, [OK], [])


def test_an_unmarked_declaration_is_red(tree: Tree) -> None:
    """A called workflow's input and secret with no marker, each named."""
    files = {
        "callee.yml": callee("      a:\n", "      t:\n"),
        "caller.yml": caller(),
    }
    want = [
        f"{TASK}: input a in callee.yml carries no forwarding marker",
        f"{TASK}: secret t in callee.yml carries no forwarding marker",
    ]
    assert tree.walk(files) == (input_forwarding.EXIT_RED, [], want)


def test_an_unforwarded_universal_input_is_red(tree: Tree) -> None:
    """A `with:` that sets another key does not forward `a`."""
    files = {
        "callee.yml": callee(UNIVERSAL_A),
        "caller.yml": caller(block="    with:\n      b: x\n"),
    }
    want = [unforwarded("caller.yml", "call", "input", "a", "callee.yml")]
    assert tree.walk(files) == (input_forwarding.EXIT_RED, [], want)


def test_an_unforwarded_universal_secret_is_red(tree: Tree) -> None:
    """A secret set under `with:` is not forwarded as a secret."""
    files = {
        "callee.yml": callee(secrets=UNIVERSAL_T),
        "caller.yml": caller(block="    with:\n      t: x\n"),
    }
    want = [unforwarded("caller.yml", "call", "secret", "t", "callee.yml")]
    assert tree.walk(files) == (input_forwarding.EXIT_RED, [], want)


def test_a_sibling_key_ends_the_block(tree: Tree) -> None:
    """A key under `env:` after `with:` forwards nothing."""
    files = {
        "callee.yml": callee(UNIVERSAL_A),
        "caller.yml": caller(block="    with:\n      b: x\n    env:\n      a: x\n"),
    }
    want = [unforwarded("caller.yml", "call", "input", "a", "callee.yml")]
    assert tree.walk(files) == (input_forwarding.EXIT_RED, [], want)


def test_a_sibling_key_ends_a_declaration_section(tree: Tree) -> None:
    """An `outputs:` key after `inputs:` is no input of the workflow."""
    text = callee(UNIVERSAL_A).replace(
        "jobs:", "    outputs:\n      o:\n        value: x\njobs:"
    )
    files = {
        "callee.yml": text,
        "caller.yml": caller(block="    with:\n      a: x\n"),
    }
    assert tree.walk(files) == (0, [OK], [])


def test_every_call_site_is_judged(tree: Tree) -> None:
    """Two jobs in two files; each that misses the key is named."""
    files = {
        "callee.yml": callee(UNIVERSAL_A),
        "one.yml": caller("first", block="    with:\n      a: x\n")
        + "  second:\n    uses: ./.github/workflows/callee.yml\n",
        "two.yml": caller("third"),
    }
    want = [
        unforwarded("one.yml", "second", "input", "a", "callee.yml"),
        unforwarded("two.yml", "third", "input", "a", "callee.yml"),
    ]
    assert tree.walk(files) == (input_forwarding.EXIT_RED, [], want)


def test_a_job_named_workflow_call_declares_nothing(tree: Tree) -> None:
    """Under `jobs:`, `workflow_call:` is a job's name."""
    files = {
        "callee.yml": callee(UNIVERSAL_A),
        "caller.yml": caller("workflow_call"),
    }
    want = [unforwarded("caller.yml", "workflow_call", "input", "a", "callee.yml")]
    assert tree.walk(files) == (input_forwarding.EXIT_RED, [], want)


def test_blank_lines_are_no_keys(tree: Tree) -> None:
    """A blank line opens nothing: the job after one is still judged."""
    files = {
        "callee.yml": "\n" + callee(UNIVERSAL_A),
        "caller.yml": f"\non: push\njobs:\n\n  call:\n    uses: ./{WF}/callee.yml\n",
    }
    want = [unforwarded("caller.yml", "call", "input", "a", "callee.yml")]
    assert tree.walk(files) == (input_forwarding.EXIT_RED, [], want)


def test_inherited_secrets_forward_no_input(tree: Tree) -> None:
    """`secrets: inherit` excuses each secret, never an input after one."""
    text = (
        "on:\n  workflow_call:\n    secrets:\n"
        + UNIVERSAL_T
        + "    inputs:\n"
        + UNIVERSAL_A
        + JOBS
    )
    files = {
        "callee.yml": text,
        "caller.yml": caller(block="    secrets: inherit\n"),
    }
    want = [unforwarded("caller.yml", "call", "input", "a", "callee.yml")]
    assert tree.walk(files) == (input_forwarding.EXIT_RED, [], want)


def test_every_universal_key_of_a_callee_is_judged(tree: Tree) -> None:
    """A discretionary key before a universal one hides nothing."""
    files = {
        "callee.yml": callee("      b: # forwarding: discretionary\n" + UNIVERSAL_A),
        "caller.yml": caller(),
    }
    want = [unforwarded("caller.yml", "call", "input", "a", "callee.yml")]
    assert tree.walk(files) == (input_forwarding.EXIT_RED, [], want)


def test_a_workflow_that_is_not_utf8_is_judged(tree: Tree) -> None:
    """Bytes that are not UTF-8 in a comment change nothing the walk reads."""
    names = tree.plant({"callee.yml": callee(UNIVERSAL_A), "caller.yml": caller()})
    caller_path = tree.tree / names[1]
    caller_path.write_bytes(b"# \xff\n" + caller_path.read_bytes())
    status = input_forwarding.main(names)
    _out, err = tree.capfd.readouterr()
    want = unforwarded("caller.yml", "call", "input", "a", "callee.yml")
    assert (status, err) == (input_forwarding.EXIT_RED, f"{want}\n")


def test_the_help_is_argparses(tree: Tree, monkeypatch: pytest.MonkeyPatch) -> None:
    """`--help` names the command, what it does and its arguments."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        input_forwarding.main(["--help"])
    assert ended.value.code == 0
    assert tree.capfd.readouterr() == (
        (
            "usage: belt input-forwarding [-h] [WORKFLOW ...]\n\n"
            "Judge every local reusable-workflow call site's forwarding\n\n"
            "positional arguments:\n"
            "  WORKFLOW\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )


def test_an_unreadable_file_is_red_by_name(tree: Tree) -> None:
    """A named workflow that is not there is a finding, not a traceback."""
    status = input_forwarding.main([f"{WF}/gone.yml"])
    _out, err = tree.capfd.readouterr()
    assert status == input_forwarding.EXIT_RED
    assert err == f"{TASK}: {WF}/gone.yml: cannot be read: No such file or directory\n"


def test_an_unreadable_file_does_not_hide_the_rest(tree: Tree) -> None:
    """A missing workflow is named, and the readable ones are judged."""
    names = tree.plant({
        "callee.yml": callee(UNIVERSAL_A),
        "caller.yml": caller(),
    })
    status = input_forwarding.main([f"{WF}/gone.yml", *names])
    out, err = tree.capfd.readouterr()
    want = [
        f"{TASK}: {WF}/gone.yml: cannot be read: No such file or directory",
        unforwarded("caller.yml", "call", "input", "a", "callee.yml"),
    ]
    assert (status, out, err.splitlines()) == (input_forwarding.EXIT_RED, "", want)


def run_task(
    tree: Path, env: support.Env, task_run: support.TaskRunner
) -> subprocess.CompletedProcess[str]:
    """Run the task's own file in the tracked tree.

    Returns:
        The finished process.

    """
    as_mise = task_run(TASK)
    return subprocess.run(
        as_mise.argv,
        cwd=tree,
        env=env(
            ORG_BELT_DIR=str(support.MISE),
            ORG_CANON_DIR=str(support.CANON),
            ORG_PYTHON=sys.executable,
        )
        | as_mise.env,
        capture_output=True,
        text=True,
    )


@pytest.mark.belt_child
def test_the_task_skips_a_tree_with_no_workflow(
    tmp_path: Path,
    env: support.Env,
    track: support.Track,
    task_run: support.TaskRunner,
) -> None:
    """No tracked workflow reaches the walk, which says so."""
    (tmp_path / "README.md").write_text("x\n")
    track(tmp_path)
    done = run_task(tmp_path, env, task_run)
    assert (done.returncode, done.stdout) == (0, f"{TASK}: no workflows, skipped\n")


@pytest.mark.belt_child
def test_the_task_reds_an_unforwarded_input(
    tmp_path: Path,
    env: support.Env,
    track: support.Track,
    task_run: support.TaskRunner,
) -> None:
    """The selection reaches the walk, and its finding the log."""
    files = {"callee.yml": callee(UNIVERSAL_A), "caller.yml": caller()}
    for name, text in files.items():
        path = tmp_path / WF / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    track(tmp_path)
    done = run_task(tmp_path, env, task_run)
    assert done.returncode == input_forwarding.EXIT_RED
    want = unforwarded("caller.yml", "call", "input", "a", "callee.yml")
    assert done.stderr.splitlines() == [want]
