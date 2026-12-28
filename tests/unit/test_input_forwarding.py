"""Table tests for input_forwarding.py, lint:input-forwarding's command (#305).

Each row here plants workflows in a tree it tracks and calls the
command's `main` in this process, as the launcher ends it, asserting
the status and every line it prints: both skips (no tracked workflow,
and no local caller), a clean tree, an unmarked declaration (excused by a file-level
default, or by nothing calling its workflow), an unforwarded universal
input and secret, a secret forwarded by name, `secrets: inherit` (which
forwards no input), a discretionary marker, a marker on a later line
of its declaration, the end of a declaration at a sibling key or a
sibling trigger, where a marker stands beside where yq attaches it
(#3455), blank lines, a job named `workflow_call`, a workflow that is
not UTF-8 or that no parser reads, a tracked file that is gone, alone and beside
readable ones it does not hide, each finding its own refusal, and the
usage error. The command reads the tracked workflows
itself (#2706): a workflow git does not track is not walked.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

from typing import TYPE_CHECKING

import pytest

from belt import findings, input_forwarding, launcher

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

TASK = "lint:input-forwarding"
OK = f"{TASK}: every universal input is forwarded at every local call site"
WF = ".github/workflows"
GONE = f"[Errno 2] No such file or directory: '{WF}/gone.yml'"
JOBS = "jobs:\n  x:\n    runs-on: ubuntu-26.04\n    steps:\n      - run: true\n"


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
    return f"on: push\njobs:\n  {job}:\n    uses: $/{WF}/{name}\n{block}"


UNIVERSAL_A = "      a: # forwarding: universal\n        type: string\n"
UNIVERSAL_T = "      t: # forwarding: universal\n        required: false\n"


class Tree:
    """Planted workflows; the walk's verdict on them."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        capfd: pytest.CaptureFixture[str],
        track: support.Track,
    ) -> None:
        """Hold the row's empty tree."""
        self.tree = tmp_path
        self.capfd = capfd
        self.track = track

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

    def run(self) -> tuple[int, list[str], list[str]]:
        """Run the command in the tree as it is tracked, as the launcher ends it.

        Returns:
            The status, then stdout's and stderr's lines.

        """
        status = launcher.ended(lambda: input_forwarding.main([]))
        out, err = self.capfd.readouterr()
        return status, out.splitlines(), err.splitlines()

    def walk(self, files: dict[str, str]) -> tuple[int, list[str], list[str]]:
        """Plant the workflows, track the tree, and run the command.

        Returns:
            The status, then stdout's and stderr's lines.

        """
        self.plant(files)
        self.track(self.tree)
        return self.run()


@pytest.fixture
def tree(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Tree:
    """Give each row its own tree, stood in as the task.

    Returns:
        The row's Tree.

    """
    as_task(TASK)
    monkeypatch.chdir(tmp_path)
    return Tree(tmp_path, capfd=capfd, track=track)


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
        pytest.param(
            {
                "callee.yml": "on:\n  workflow_call:\n    inputs:\n" + JOBS,
                "caller.yml": caller(),
            },
            id="an inputs key with no value",
        ),
        pytest.param(
            {
                "callee.yml": JOBS
                + "on:\n  workflow_call:\n    inputs:\n      a:\n"
                + "        type: string\n        # forwarding: discretionary\n",
                "caller.yml": caller(),
            },
            id="a last declaration that ends with its file",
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
    assert tree.walk(files) == (1, [], want)


def test_an_unforwarded_universal_input_is_red(tree: Tree) -> None:
    """A `with:` that sets another key does not forward `a`."""
    files = {
        "callee.yml": callee(UNIVERSAL_A),
        "caller.yml": caller(block="    with:\n      b: x\n"),
    }
    want = [unforwarded("caller.yml", "call", "input", "a", "callee.yml")]
    assert tree.walk(files) == (1, [], want)


def test_an_unforwarded_universal_secret_is_red(tree: Tree) -> None:
    """A secret set under `with:` is not forwarded as a secret."""
    files = {
        "callee.yml": callee(secrets=UNIVERSAL_T),
        "caller.yml": caller(block="    with:\n      t: x\n"),
    }
    want = [unforwarded("caller.yml", "call", "secret", "t", "callee.yml")]
    assert tree.walk(files) == (1, [], want)


def test_a_flow_style_with_forwards_its_keys(tree: Tree) -> None:
    """A `with` in flow style forwards the key it holds, and only that (#3455)."""
    files = {
        "callee.yml": callee(UNIVERSAL_A + UNIVERSAL_A.replace("a:", "b:")),
        "caller.yml": caller(block="    with: {a: x}\n"),
    }
    want = [unforwarded("caller.yml", "call", "input", "b", "callee.yml")]
    assert tree.walk(files) == (1, [], want)


def test_a_quoted_input_name_is_a_declaration(tree: Tree) -> None:
    """A quoted key is its key: the unforwarded input under one is red (#3455)."""
    files = {
        "callee.yml": callee(UNIVERSAL_A.replace("a:", '"a":')),
        "caller.yml": caller(),
    }
    want = [unforwarded("caller.yml", "call", "input", "a", "callee.yml")]
    assert tree.walk(files) == (1, [], want)


@pytest.mark.parametrize(
    "inputs",
    [
        pytest.param(
            "      a:\n        # forwarding: discretionary\n      b:\n",
            id="on the line after an input with no value",
        ),
        pytest.param(
            "      a:\n        type: string\n"
            "          # forwarding: discretionary\n      b:\n",
            id="right of the next input",
        ),
        pytest.param(
            "      a:\n        type: string\n"
            "      # forwarding: discretionary\n      b:\n",
            id="above the next input",
        ),
        pytest.param(
            "      a:\n        type: string\n  # forwarding: discretionary\n      b:\n",
            id="left of the inputs key",
        ),
    ],
)
def test_a_marker_is_of_the_declaration_it_stands_in(inputs: str, tree: Tree) -> None:
    """A marker below `a` and above `b` is `a`'s, wherever yq attaches it (#3452)."""
    files = {"callee.yml": callee(inputs), "caller.yml": caller()}
    want = [f"{TASK}: input b in callee.yml carries no forwarding marker"]
    assert tree.walk(files) == (1, [], want)


@pytest.mark.parametrize("indent", ["      ", "          "], ids=["at it", "right"])
def test_a_marker_above_the_first_declaration_is_no_ones(
    indent: str, tree: Tree
) -> None:
    """A comment before the first input's line stands in no declaration (#3452)."""
    files = {
        "callee.yml": callee(f"{indent}# forwarding: discretionary\n      a:\n"),
        "caller.yml": caller(),
    }
    want = [f"{TASK}: input a in callee.yml carries no forwarding marker"]
    assert tree.walk(files) == (1, [], want)


@pytest.mark.parametrize("after", ["", "\n"], ids=["no blank", "blank"])
def test_a_marker_below_the_last_declaration_is_its_own(after: str, tree: Tree) -> None:
    """A marker after the last key of the last input marks it, not the one before."""
    marked = f"        # forwarding: universal\n{after}"
    files = {
        "callee.yml": callee(
            "      a: # forwarding: discretionary\n      b:\n"
            "        type: string\n" + marked
        ),
        "caller.yml": caller(),
    }
    want = [unforwarded("caller.yml", "call", "input", "b", "callee.yml")]
    assert tree.walk(files) == (1, [], want)


def test_the_last_marker_in_a_declaration_holds(tree: Tree) -> None:
    """A universal marker below a discretionary one makes the input universal."""
    files = {
        "callee.yml": callee(
            "      a: # forwarding: discretionary\n"
            "        type: string\n        # forwarding: universal\n"
        ),
        "caller.yml": caller(),
    }
    want = [unforwarded("caller.yml", "call", "input", "a", "callee.yml")]
    assert tree.walk(files) == (1, [], want)


def test_inputs_behind_an_alias_are_unmarked(tree: Tree) -> None:
    """The anchor's markers are its own: a declaration with no line has none."""
    files = {
        "callee.yml": "on:\n  workflow_call:\n    inputs: &keys\n"
        + UNIVERSAL_A
        + "    secrets: *keys\n"
        + JOBS,
        "caller.yml": caller(block="    with:\n      a: x\n"),
    }
    want = [f"{TASK}: secret a in callee.yml carries no forwarding marker"]
    assert tree.walk(files) == (1, [], want)


def test_a_marker_at_the_sections_indent_is_no_declarations(tree: Tree) -> None:
    """Below the last input, a comment no deeper than `inputs:` marks nothing."""
    files = {
        "callee.yml": callee(
            "      a:\n        type: string\n    # forwarding: discretionary\n",
            "      t: # forwarding: discretionary\n",
        ),
        "caller.yml": caller(),
    }
    want = [f"{TASK}: input a in callee.yml carries no forwarding marker"]
    assert tree.walk(files) == (1, [], want)


def test_a_sibling_key_ends_the_block(tree: Tree) -> None:
    """A key under `env:` after `with:` forwards nothing."""
    files = {
        "callee.yml": callee(UNIVERSAL_A),
        "caller.yml": caller(block="    with:\n      b: x\n    env:\n      a: x\n"),
    }
    want = [unforwarded("caller.yml", "call", "input", "a", "callee.yml")]
    assert tree.walk(files) == (1, [], want)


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
        + "  second:\n    uses: $/.github/workflows/callee.yml\n",
        "two.yml": caller("third"),
    }
    want = [
        unforwarded("one.yml", "second", "input", "a", "callee.yml"),
        unforwarded("two.yml", "third", "input", "a", "callee.yml"),
    ]
    assert tree.walk(files) == (1, [], want)


def test_a_job_named_workflow_call_declares_nothing(tree: Tree) -> None:
    """Under `jobs:`, `workflow_call:` is a job's name."""
    files = {
        "callee.yml": callee(UNIVERSAL_A),
        "caller.yml": caller("workflow_call"),
    }
    want = [unforwarded("caller.yml", "workflow_call", "input", "a", "callee.yml")]
    assert tree.walk(files) == (1, [], want)


def test_blank_lines_are_no_keys(tree: Tree) -> None:
    """A blank line opens nothing: the job after one is still judged."""
    files = {
        "callee.yml": "\n" + callee(UNIVERSAL_A),
        "caller.yml": f"\non: push\njobs:\n\n  call:\n    uses: $/{WF}/callee.yml\n",
    }
    want = [unforwarded("caller.yml", "call", "input", "a", "callee.yml")]
    assert tree.walk(files) == (1, [], want)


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
    assert tree.walk(files) == (1, [], want)


def test_every_universal_key_of_a_callee_is_judged(tree: Tree) -> None:
    """A discretionary key before a universal one hides nothing."""
    files = {
        "callee.yml": callee("      b: # forwarding: discretionary\n" + UNIVERSAL_A),
        "caller.yml": caller(),
    }
    want = [unforwarded("caller.yml", "call", "input", "a", "callee.yml")]
    assert tree.walk(files) == (1, [], want)


def test_a_workflow_that_is_not_utf8_is_refused_by_name(tree: Tree) -> None:
    """Bytes that are not UTF-8: that file is refused, and the rest judged (#3455)."""
    tree.plant({"callee.yml": callee(UNIVERSAL_A), "caller.yml": caller()})
    (tree.tree / WF / "bad.yml").write_bytes(b"# \xff\n" + caller().encode())
    tree.track(tree.tree)
    want = [
        f"{TASK}: {WF}/bad.yml: not UTF-8: byte 2 cannot be decoded",
        unforwarded("caller.yml", "call", "input", "a", "callee.yml"),
    ]
    assert tree.run() == (1, [], want)


def test_a_workflow_no_parser_reads_is_refused_by_name(tree: Tree) -> None:
    """A tab for indentation: that file is refused, and the rest judged (#3452)."""
    files = {
        "bad.yml": "on: push\n\tx: y\n",
        "callee.yml": callee(UNIVERSAL_A),
        "caller.yml": caller(),
    }
    status, out, err = tree.walk(files)
    assert (status, out, err[1:]) == (
        1,
        [],
        [unforwarded("caller.yml", "call", "input", "a", "callee.yml")],
    )
    assert err[0].startswith(f"{TASK}: {WF}/bad.yml: Error: bad file '-': go-yaml")


def test_a_call_that_is_no_mapping_is_refused_by_name(tree: Tree) -> None:
    """A `workflow_call` that holds a list declares nothing that can be read."""
    status, out, err = tree.walk({"a.yml": "on:\n  workflow_call: [x]\n" + JOBS})
    assert (status, out, len(err)) == (1, [], 1)
    assert err[0].startswith(f"{TASK}: {WF}/a.yml: on.workflow_call")


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes no argument: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        input_forwarding.main([f"{WF}/a.yml"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt input-forwarding [-h]",
        f"belt input-forwarding: error: unrecognized arguments: {WF}/a.yml",
    ]


def gone(tree: Tree) -> None:
    """Track a workflow, then remove it from the tree."""
    tree.plant({"gone.yml": "on: push\n"})
    tree.track(tree.tree)
    (tree.tree / WF / "gone.yml").unlink()


def test_an_unreadable_file_is_refused_by_name(tree: Tree) -> None:
    """A tracked workflow that is not there is a refusal, not a traceback."""
    gone(tree)
    with pytest.RaisesGroup(
        pytest.RaisesExc(
            findings.RefusedError,
            check=lambda error: (
                (str(error), error.subject, error.status) == (GONE, f"{WF}/gone.yml", 1)
            ),
        )
    ):
        input_forwarding.main([])
    assert tree.run() == (
        1,
        [],
        [f"{TASK}: {WF}/gone.yml: {GONE}"],
    )


def test_an_unreadable_file_does_not_hide_the_rest(tree: Tree) -> None:
    """A missing workflow is named first, and the readable ones are judged."""
    tree.plant({"callee.yml": callee(UNIVERSAL_A), "caller.yml": caller()})
    gone(tree)
    want = [
        f"{TASK}: {WF}/gone.yml: {GONE}",
        unforwarded("caller.yml", "call", "input", "a", "callee.yml"),
    ]
    assert tree.run() == (1, [], want)


def test_only_the_tracked_workflows_are_walked(tree: Tree) -> None:
    """An untracked caller that forwards nothing is not judged (#2706)."""
    tree.plant({
        "callee.yml": callee(UNIVERSAL_A),
        "caller.yml": caller(block="    with:\n      a: x\n"),
    })
    tree.track(tree.tree)
    tree.plant({"loose.yml": caller("loose")})
    assert tree.run() == (0, [OK], [])
