"""workflow_yaml.py reads every shape a workflow can take (#1840).

The fixture is one workflow holding each shape the hand readers it
replaced did not know: a three-entry `needs:` list where a step's
indent would be, a single-quoted `run:`, a block header carrying a
comment (#1837), a flow mapping, a quoted `"run"` key, a folded block,
an anchored block and its alias, a step list at its key's own indent,
a reusable-workflow caller with no steps, and `defaults: run:`, which
holds a mapping and is no command. Each row reads one of them; the
refusals are asserted by message. A document of the wrong shape is
refused naming where, whether a file holds it or, where yq cannot
print it, a yq on PATH that prints it.

The readers the laws share (#3453) have a row for each form a workflow
can write what they read in: every place a comment can stand, with its
line, its column and what stands on the next line; where a node stands;
a `uses:` of a job, of a step and through an alias; the three forms of
`on` and of `runs-on`; and a grant, by which level states it.

Run through the gate as `mise run test`, with the belt's yq on PATH.
"""

import json
from typing import TYPE_CHECKING, Literal

import pytest

from belt import decoded, workflow_yaml
from tests.support.answering import Answer, answering

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

FIXTURE = """\
name: every shape
on: push
defaults:
  run:
    shell: bash
jobs:
  first:
    needs:
      - one
      - two
      - three
    runs-on: ubuntu-latest
    steps:
      - name: commented header
        run: |  # the comment #1837 hid a body behind
          echo one
          echo two
      - name: single
        run: 'echo "single"'
      - name: double
        shell: sh
        run: "echo double"
      - {name: flow, run: echo flow}
      - "run": echo quoted key
      - name: folded
        run: >-
          echo folded
          across lines
      - name: anchored
        run: &body |
          echo anchored
      - name: alias
        run: *body
      - name: inputs
        uses: example/action@0000000000000000000000000000000000000000
        with:
          path: one
          key: two
          run: echo $x
      - name: boolean
        run: true
      - name: number
        run: 1.10
  flush:
    steps:
    - name: at its key's indent
      run: echo flush
  caller:
    uses: example/repo/.github/workflows/ci.yml@0000000000000000000000000000000000000000
"""

ACTION = """\
name: an action
runs:
  using: composite
  steps:
    - name: inside
      shell: bash
      run: echo action
"""


class Fixture:
    """The fixture, read once per row from a file of its own."""

    def __init__(self, tmp_path: Path) -> None:
        """Write the fixture and the action to a scratch directory."""
        self.dir = tmp_path
        self.workflow = self.dir / "workflow.yml"
        self.workflow.write_text(FIXTURE)
        self.action = self.dir / "action.yml"
        self.action.write_text(ACTION)

    def first(self) -> list[dict[str, object]]:
        """Read the first job's steps.

        Returns:
            Its steps.

        """
        return workflow_yaml.steps(
            workflow_yaml.jobs(workflow_yaml.document(self.workflow))["first"]
        )


@pytest.fixture
def fixture_state(tmp_path: Path) -> Fixture:
    """Give each row its own Fixture.

    Returns:
        The row's Fixture.

    """
    return Fixture(tmp_path)


def test_a_needs_list_is_not_steps(fixture_state: Fixture) -> None:
    """A three-entry `needs:` list sits at a step's indent; it is no step."""
    names = [step.get("name") for step in fixture_state.first()]
    want = [
        "commented header",
        "single",
        "double",
        "flow",
        None,
        "folded",
        "anchored",
        "alias",
        "inputs",
        "boolean",
        "number",
    ]
    assert want == names


def test_a_single_quoted_run_comes_back_without_its_quotes(
    fixture_state: Fixture,
) -> None:
    """The value is what bash receives, not the YAML that spelt it."""
    (single,) = [s for s in fixture_state.first() if s.get("name") == "single"]
    assert single["run"] == 'echo "single"'


def test_a_commented_block_header_keeps_its_body(fixture_state: Fixture) -> None:
    """#1837: a comment after `|` hid a step's whole body."""
    (step,) = [s for s in fixture_state.first() if s.get("name") == "commented header"]
    assert step["run"] == "echo one\necho two\n"


def test_every_written_shape_is_read(fixture_state: Fixture) -> None:
    """Flow, quoted key, double quotes, folded, anchor and alias."""
    runs = [step.get("run") for step in fixture_state.first()]
    want = [
        "echo one\necho two\n",
        'echo "single"',
        "echo double",
        "echo flow",
        "echo quoted key",
        "echo folded across lines",
        "echo anchored\n",
        "echo anchored\n",
        None,
        True,
        1.1,
    ]
    assert want == runs


def test_with_is_a_mapping(fixture_state: Fixture) -> None:
    """A step's inputs are nested, in file order."""
    (step,) = [s for s in fixture_state.first() if s.get("name") == "inputs"]
    assert step["with"] == {"path": "one", "key": "two", "run": "echo $x"}


def test_a_step_list_at_its_key_indent_is_read(fixture_state: Fixture) -> None:
    """`- ` flush with `steps:` is the same list."""
    found = workflow_yaml.jobs(workflow_yaml.document(fixture_state.workflow))["flush"]
    assert workflow_yaml.steps(found) == [
        {"name": "at its key's indent", "run": "echo flush"}
    ]


def test_a_reusable_workflow_caller_has_no_steps(fixture_state: Fixture) -> None:
    """A job that only `uses:` another workflow returns an empty list."""
    found = workflow_yaml.jobs(workflow_yaml.document(fixture_state.workflow))["caller"]
    assert workflow_yaml.steps(found) == []


def test_an_action_reads_through_its_runs(fixture_state: Fixture) -> None:
    """A composite action's steps are `runs.steps`."""
    action = workflow_yaml.document(fixture_state.action)
    assert workflow_yaml.steps(decoded.as_object(action["runs"], "runs")) == [
        {"name": "inside", "shell": "bash", "run": "echo action"}
    ]


# Each block header, commented or not, and the text bash receives from
# a body of `a: b` then `echo x` under it (#1837).
HEADERS = {
    "|": "a: b\necho x\n",
    "|-": "a: b\necho x",
    "|+": "a: b\necho x\n",
    ">": "a: b echo x\n",
    ">-": "a: b echo x",
    ">2": "a: b echo x\n",
    "|2-": "a: b\necho x",
    "|-2": "a: b\necho x",
    "| # note": "a: b\necho x\n",
    ">- # note": "a: b echo x",
}


class Headers(Fixture):
    """Every block header opens its body, in `run:` and in an input."""

    def read(self, text: str) -> list[dict[str, object]]:
        """Read the one job of a workflow written for a row.

        Returns:
            Its steps.

        """
        path = self.dir / "headers.yml"
        path.write_text(text)
        (job,) = workflow_yaml.jobs(workflow_yaml.document(path)).values()
        return workflow_yaml.steps(job)


@pytest.fixture
def headers(tmp_path: Path) -> Headers:
    """Give each row its own Headers.

    Returns:
        The row's Headers.

    """
    return Headers(tmp_path)


@pytest.mark.parametrize(("header", "want"), HEADERS.items())
def test_each_header_form_opens_a_block(
    headers: Headers, header: str, want: str
) -> None:
    """Each chomping and indentation form, commented or not."""
    found = headers.read(
        "jobs:\n  j:\n    steps:\n      - name: s\n"
        f"        run: {header}\n          a: b\n          echo x\n"
    )
    assert found == [{"name": "s", "run": want}]


def test_an_input_header_opens_a_block(headers: Headers) -> None:
    """`with:` `script: | # note` is read as its body too."""
    found = headers.read(
        "jobs:\n  j:\n    steps:\n      - name: s\n        with:\n"
        "          script: | # note\n            a: b\n            echo x\n"
    )
    assert found == [{"name": "s", "with": {"script": "a: b\necho x\n"}}]


def test_a_value_that_is_not_a_header_is_one_line(headers: Headers) -> None:
    """A pipe and a comment inside a command are not a header."""
    found = headers.read(
        "jobs:\n  j:\n    steps:\n      - name: s\n        run: echo a | cat # note\n"
    )
    assert found == [{"name": "s", "run": "echo a | cat"}]


def test_jobs_are_in_file_order(fixture_state: Fixture) -> None:
    """The mapping's order is the file's."""
    found = workflow_yaml.jobs(workflow_yaml.document(fixture_state.workflow))
    assert list(found) == ["first", "flush", "caller"]


def test_on_stays_the_string_on(fixture_state: Fixture) -> None:
    """YAML 1.1's boolean `on` is not what yq reads."""
    found = workflow_yaml.document(fixture_state.workflow)
    assert found["on"] == "push"


def test_a_file_with_no_jobs_has_none(fixture_state: Fixture) -> None:
    """An action has no `jobs`; reading them is empty, not an error."""
    assert workflow_yaml.jobs(workflow_yaml.document(fixture_state.action)) == {}


def test_a_file_yq_cannot_parse_is_refused_with_its_message(
    fixture_state: Fixture,
) -> None:
    """Never an empty document: yq's own message, by file."""
    broken = fixture_state.dir / "broken.yml"
    broken.write_text("jobs: [\n")
    with pytest.raises(decoded.UndecodableError, match="did not find") as refused:
        workflow_yaml.document(broken)
    assert refused.value.subject == str(broken)
    assert str(refused.value).startswith("Error: bad file ")


def test_a_missing_file_is_refused(fixture_state: Fixture) -> None:
    """A path that is not there is not an empty workflow: the system's words."""
    absent = fixture_state.dir / "absent.yml"
    with pytest.raises(decoded.UndecodableError) as refused:
        workflow_yaml.document(absent)
    assert (refused.value.subject, str(refused.value)) == (
        str(absent),
        f"[Errno 2] No such file or directory: '{absent}'",
    )


def test_a_file_that_is_not_utf8_is_refused(fixture_state: Fixture) -> None:
    """In the words every text the belt reads is refused in, not yq's."""
    broken = fixture_state.dir / "latin.yml"
    broken.write_bytes(b"on: \xff\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        workflow_yaml.document(broken)
    assert (refused.value.subject, str(refused.value)) == (
        str(broken),
        "not UTF-8: byte 4 cannot be decoded",
    )


def test_a_document_that_is_no_mapping_is_refused(fixture_state: Fixture) -> None:
    """A list at the top is not a workflow."""
    listed = fixture_state.dir / "list.yml"
    listed.write_text("- one\n- two\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        workflow_yaml.document(listed)
    assert (refused.value.subject, str(refused.value)) == (
        str(listed),
        "the document is not an object",
    )


def test_bytes_are_read_as_a_file_is() -> None:
    """What an API answers, a CRLF in it a line break."""
    source = b"on: push # c\r\njobs: {}\r\n"
    assert workflow_yaml.load_document(source) == {
        "on": "push",
        "jobs": {},
    }


@pytest.mark.parametrize(
    ("source", "said"),
    [
        pytest.param(
            b"on: \xff\n", "not UTF-8: byte 4 cannot be decoded", id="not UTF-8"
        ),
        pytest.param(b"on: [\n", "Error: bad file '-': ", id="not YAML"),
        pytest.param(b"a: 1\n---\nb: 1\n", "holds 2 YAML documents", id="several"),
        pytest.param(b"- a\n", "the document is not an object", id="no mapping"),
        pytest.param(b"", "the document is not an object", id="nothing"),
    ],
)
def test_bytes_are_refused_with_no_subject(source: bytes, said: str) -> None:
    """Each of a file's refusals; what the bytes are is the caller's to say."""
    with pytest.raises(decoded.UndecodableError) as refused:
        workflow_yaml.load_document(source)
    words = str(refused.value)
    assert (refused.value.subject, words[: len(said)]) == ("", said)


BREAKS = pytest.mark.parametrize("ends", ["\r", "\x85", "\u2028", "\u2029"])


@BREAKS
def test_a_character_yq_alone_ends_a_line_at_is_refused(
    ends: str, tmp_path: Path
) -> None:
    """A file by its name and git's line, bytes with no subject (#3566)."""
    path = tmp_path / "w.yml"
    source = f"on: push\r\n# a\f\njobs: {{}} # b{ends}c\n".encode()
    path.write_bytes(source)
    said = f"line 3 holds a U+{ord(ends):04X}, which ends a line in YAML and not in git"
    readers: list[tuple[str, Callable[[], object]]] = [
        (str(path), lambda: workflow_yaml.document(path)),
        (str(path), lambda: workflow_yaml.runs(path)),
        (str(path), lambda: workflow_yaml.uses(path)),
        ("", lambda: workflow_yaml.load_document(source)),
    ]
    for subject, read in readers:
        with pytest.raises(decoded.UndecodableError) as refused:
            read()
        assert (refused.value.subject, str(refused.value)) == (subject, said)


class Runs(Fixture):
    """`runs()` places each `run:` value and says how it was written."""

    def read_steps(self, steps: str) -> list[tuple[str, bool]]:
        """Read a job of the given step lines through runs().

        Returns:
            Each record's text and whether it is an alias.

        """
        path = self.dir / "steps.yml"
        path.write_text(f"jobs:\n  j:\n    steps:\n{steps}")
        return [(r.text, r.alias) for r in workflow_yaml.runs(path)]


@pytest.fixture
def runs_state(tmp_path: Path) -> Runs:
    """Give each row its own Runs.

    Returns:
        The row's Runs.

    """
    return Runs(tmp_path)


def test_every_run_value_is_one_record(runs_state: Runs) -> None:
    """Line, style, text, name, shell, path, and the alias."""
    run = workflow_yaml.Run
    steps = "jobs/first/steps"
    want = [
        run(
            15,
            "literal",
            "echo one\necho two\n",
            "commented header",
            None,
            f"{steps}/0",
            alias=False,
        ),
        run(19, "single", 'echo "single"', "single", None, f"{steps}/1", alias=False),
        run(22, "double", "echo double", "double", "sh", f"{steps}/2", alias=False),
        run(23, "", "echo flow", "flow", None, f"{steps}/3", alias=False),
        run(24, "", "echo quoted key", None, None, f"{steps}/4", alias=False),
        run(
            26,
            "folded",
            "echo folded across lines",
            "folded",
            None,
            f"{steps}/5",
            alias=False,
        ),
        run(
            30,
            "literal",
            "echo anchored\n",
            "anchored",
            None,
            f"{steps}/6",
            alias=False,
        ),
        run(33, "", "echo anchored\n", "alias", None, f"{steps}/7", alias=True),
        run(41, "", "true", "boolean", None, f"{steps}/9", alias=False),
        run(43, "", "1.10", "number", None, f"{steps}/10", alias=False),
        run(
            47,
            "",
            "echo flush",
            "at its key's indent",
            None,
            "jobs/flush/steps/0",
            alias=False,
        ),
    ]
    assert want == workflow_yaml.runs(runs_state.workflow)


def test_defaults_run_is_no_command(runs_state: Runs) -> None:
    """`defaults: run:` holds a mapping; no record names it."""
    paths = [r.path for r in workflow_yaml.runs(runs_state.workflow)]
    assert "defaults" not in paths
    assert all(p.startswith("jobs/") for p in paths), paths


def test_an_input_named_run_is_no_command(runs_state: Runs) -> None:
    """`with: run:` is an input to the action; no record names it (#1861)."""
    inputs = runs_state.dir / "inputs.yml"
    inputs.write_text(
        "jobs:\n  j:\n    steps:\n      - uses: a/b@c\n        with:\n"
        "          run: echo $x\n      - {uses: a/b@c, with: {run: echo $y}}\n"
        "      - run: echo step\n"
    )
    texts = [r.text for r in workflow_yaml.runs(inputs)]
    assert texts == ["echo step"]


def test_a_run_yaml_reads_as_no_string_is_its_text(runs_state: Runs) -> None:
    """`run: true` and `run: 1.10` are what GitHub runs, as written (#1861)."""
    found = {
        r.name: (r.text, r.style)
        for r in workflow_yaml.runs(runs_state.workflow)
        if r.name in {"boolean", "number"}
    }
    assert found == {"boolean": ("true", ""), "number": ("1.10", "")}


def test_an_alias_of_a_non_string_is_its_anchors_text(runs_state: Runs) -> None:
    """`run: *a` of `run: &a true` is `true`, as the anchor is (#1861)."""
    found = runs_state.read_steps(
        "      - run: &a true\n      - run: *a\n      - run: &b 1.10\n      - run: *b\n"
    )
    assert found == [("true", False), ("true", True), ("1.10", False), ("1.10", True)]


@pytest.mark.parametrize(
    ("jobs", "want"),
    [
        pytest.param(
            "  j:\n    strategy:\n      matrix:\n        s: &s\n"
            "          - run: x\n    steps: *s\n",
            [(6, "x", "jobs/j/steps/0", False)],
            id="a list anchored outside every steps",
        ),
        pytest.param(
            "  j:\n    steps: &s\n      - run: x\n  k:\n    steps: *s\n",
            [(4, "x", "jobs/j/steps/0", False)],
            id="a list two jobs share",
        ),
        pytest.param(
            "  j:\n    steps:\n      - &s\n        run: x\n      - *s\n",
            [(5, "x", "jobs/j/steps/0", False)],
            id="a step that is an alias",
        ),
        pytest.param(
            "  j:\n    env: {A: &x x}\n    steps:\n      - run: y\n"
            "      - run: *x\n      - run: *x\n",
            [
                (3, "x", "jobs/j/steps/1", False),
                (5, "y", "jobs/j/steps/0", False),
                (7, "x", "jobs/j/steps/2", True),
            ],
            id="a value anchored on no run",
        ),
        pytest.param(
            "  j:\n    strategy:\n      matrix:\n        s: &s\n"
            "          - run: &x x\n    steps:\n      - run: *x\n"
            "  k:\n    steps: *s\n",
            [(6, "x", "jobs/j/steps/0", False)],
            id="a value given by an alias before its own step",
        ),
        pytest.param(
            "  j:\n    steps:\n      - run: &x\n          x\n",
            [(5, "x", "jobs/j/steps/0", False)],
            id="a plain value below its anchor",
        ),
        pytest.param(
            "  j:\n    steps:\n      - run: &x\n        name: x\n",
            [(4, "", "jobs/j/steps/0", False)],
            id="nothing behind an anchor",
        ),
        pytest.param(
            "  j:\n    steps:\n      - run: &x x\n      - env: {A: &x y}\n"
            "        run: *x\n      - run: &x z\n",
            [
                (4, "x", "jobs/j/steps/0", False),
                (5, "y", "jobs/j/steps/1", False),
                (7, "z", "jobs/j/steps/2", False),
            ],
            id="an anchor's name used again, below its alias too",
        ),
    ],
)
def test_a_script_is_given_once_where_it_is_written(
    tmp_path: Path, jobs: str, want: list[tuple[int, str, str, bool]]
) -> None:
    """Whatever names it: a step's value, a step or a whole list (#3654)."""
    found = workflow_yaml.runs(planted(tmp_path, f"jobs:\n{jobs}"))
    assert [(run.line, run.text, run.path, run.alias) for run in found] == want


@pytest.mark.parametrize(
    "other",
    [
        pytest.param({"line": 2}, id="one below it"),
        pytest.param({"name": "b"}, id="one of another name"),
    ],
)
def test_an_alias_yq_names_no_anchor_for_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, other: dict[str, object]
) -> None:
    """Never a script left out: one below the alias is not the one it names."""
    stub = tmp_path / "yq"
    answer = RAN | {"anchors": [ANCHOR | other]}
    stub.write_text(f"#!/bin/sh\nprintf '%s\\n' '{json.dumps(answer)}'\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    path = planted(tmp_path, "*a\n&a x\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        workflow_yaml.runs(path)
    assert (refused.value.subject, str(refused.value)) == (
        str(path),
        "no anchor stands above *a",
    )


def test_a_null_run_is_no_command(runs_state: Runs) -> None:
    """`run: ~`, `run: null` and a bare `run:` are empty text (#1861)."""
    found = runs_state.read_steps(
        "      - run: ~\n      - run: null\n      - run:\n        name: bare\n"
    )
    assert found == [("", False), ("", False), ("", False)]


def test_an_action_run_is_placed(runs_state: Runs) -> None:
    """A composite action's step is read with its shell."""
    want = [
        workflow_yaml.Run(
            7, "", "echo action", "inside", "bash", "runs/steps/0", alias=False
        )
    ]
    assert want == workflow_yaml.runs(runs_state.action)


def test_a_file_yq_cannot_parse_is_refused(runs_state: Runs) -> None:
    """runs() refuses as document() does."""
    broken = runs_state.dir / "broken.yml"
    broken.write_text("jobs: [\n")
    with pytest.raises(decoded.UndecodableError, match="did not find") as refused:
        workflow_yaml.runs(broken)
    assert refused.value.subject == str(broken)


# One scalar of REMARKS's shape, one record of NODES's, of RUNS's, of
# USES's and of SCALARS's, and a REMARKS answer that reads nothing.
TEXT: dict[str, object] = {"line": 1, "column": 1, "text": ""}
NOTHING: dict[str, object] = {"scalars": [], "comments": []}
NODE: dict[str, object] = {
    "line": 1,
    "column": 1,
    "path": "on",
    "key": True,
    "item": False,
}
RECORD: dict[str, object] = {
    "line": 1,
    "column": 1,
    "style": "",
    "shell": None,
    "name": None,
    "path": "jobs/j/steps/0",
    "null": False,
    "run": "echo",
}
ANCHOR: dict[str, object] = {"name": "a", "line": 1, "column": 1}
RAN: dict[str, object] = {"anchors": [ANCHOR], "runs": [RECORD]}
WRONG_ANCHORS: tuple[tuple[dict[str, object], str], ...] = (
    ({"name": 1}, "name is not a string"),
    ({"line": "1"}, "line is not an integer"),
    ({"column": "1"}, "column is not an integer"),
)
WRONG_RECORDS: tuple[tuple[dict[str, object], str], ...] = (
    ({"line": "1"}, "line is not an integer"),
    ({"column": "1"}, "column is not an integer"),
    ({"style": 1}, "style is not a string"),
    ({"run": 1}, "run is not a string"),
    ({"null": 1}, "null is not a boolean"),
    ({"name": 1}, "name is not a string"),
    ({"shell": 1}, "shell is not a string"),
    ({"path": 1}, "path is not a string"),
)
USE: dict[str, object] = {
    "line": 1,
    "column": 1,
    "style": "",
    "start": 1,
    "path": "jobs/j",
    "uses": "a/b@c",
    "comment": "",
    "holder": {},
}
WRONG_TEXTS: tuple[tuple[dict[str, object], str], ...] = (
    ({"line": "1"}, "line is not an integer"),
    ({"column": "1"}, "column is not an integer"),
    ({"text": 1}, "text is not a string"),
)
# USES's answer for a workflow, and each field of a record of it wrong.
HOLDS: dict[str, object] = {"workflow": True, "uses": []}
WRONG_USES: tuple[tuple[dict[str, object], str], ...] = (
    ({"line": "1"}, "line is not an integer"),
    ({"column": "1"}, "column is not an integer"),
    ({"style": 1}, "style is not a string"),
    ({"start": "1"}, "start is not an integer"),
    ({"path": 1}, "path is not a string"),
    ({"uses": None}, "jobs/j/uses is not a string"),
    ({"comment": 1}, "comment is not a string"),
    ({"holder": 1}, "holder is not an object"),
)
SCALAR: dict[str, object] = {
    "line": 1,
    "column": 1,
    "path": "on",
    "key": True,
    "style": "",
    "text": "on",
}
# An answer to each reader's expression in a shape yq does not print, or,
# for a `uses` that is no string, one a file can hold; and the refusal.
WRONG_ANSWERS: tuple[tuple[Callable[[Path], object], object, str], ...] = (
    (workflow_yaml.remarks, [], "remarks is not an object"),
    (workflow_yaml.remarks, NOTHING | {"scalars": 1}, "scalars is not a list"),
    (workflow_yaml.remarks, NOTHING | {"comments": 1}, "comments is not a list"),
    (
        workflow_yaml.remarks,
        NOTHING | {"scalars": [TEXT, 1]},
        "scalars[1] is not an object",
    ),
    *(
        (
            workflow_yaml.remarks,
            NOTHING | {"scalars": [TEXT, TEXT | wrong]},
            f"scalars[1].{where}",
        )
        for wrong, where in WRONG_TEXTS
    ),
    (
        workflow_yaml.remarks,
        NOTHING | {"comments": ["", 1]},
        "comments[1] is not a string",
    ),
    (
        workflow_yaml.remarks,
        NOTHING | {"comments": ["m", "m"]},
        "its comments and yq's differ: [] only in the text, ['m', 'm'] only in yq's",
    ),
    (workflow_yaml.nodes, {}, "nodes is not a list"),
    (workflow_yaml.nodes, [NODE, 1], "nodes[1] is not an object"),
    (workflow_yaml.nodes, [NODE | {"line": "1"}], "line is not an integer"),
    (workflow_yaml.nodes, [NODE | {"column": "1"}], "column is not an integer"),
    (workflow_yaml.nodes, [NODE | {"item": 1}], "item is not a boolean"),
    *(
        (
            workflow_yaml.nodes,
            [NODE | {"line": line, "column": column}],
            f"line {line}, column {column} is no place in the file",
        )
        for line, column in ((0, 1), (2, 1), (1, 0), (1, 6))
    ),
    (workflow_yaml.runs, [], "the answer is not an object"),
    (workflow_yaml.runs, RAN | {"anchors": 1}, "anchors is not a list"),
    (
        workflow_yaml.runs,
        RAN | {"anchors": [ANCHOR, 1]},
        "anchors[1] is not an object",
    ),
    *(
        (
            workflow_yaml.runs,
            RAN | {"anchors": [ANCHOR, ANCHOR | wrong]},
            f"anchors[1].{where}",
        )
        for wrong, where in WRONG_ANCHORS
    ),
    (workflow_yaml.runs, RAN | {"runs": 1}, "runs is not a list"),
    (workflow_yaml.runs, RAN | {"runs": [RECORD, 1]}, "runs[1] is not an object"),
    *(
        (workflow_yaml.runs, RAN | {"runs": [RECORD | wrong]}, where)
        for wrong, where in WRONG_RECORDS
    ),
    (workflow_yaml.nodes, [NODE | {"path": 1}], "path is not a string"),
    (workflow_yaml.nodes, [NODE | {"key": 1}], "key is not a boolean"),
    (workflow_yaml.uses, [], "answers[0] is not an object"),
    (workflow_yaml.uses, {"workflow": 1}, "workflow is not a boolean"),
    (workflow_yaml.uses, HOLDS | {"uses": 1}, "uses is not a list"),
    (workflow_yaml.uses, HOLDS | {"uses": [USE, 1]}, "uses[1] is not an object"),
    *(
        (workflow_yaml.uses, HOLDS | {"uses": [USE | wrong]}, where)
        for wrong, where in WRONG_USES
    ),
    (workflow_yaml.scalars, {}, "scalars is not a list"),
    (workflow_yaml.scalars, [SCALAR, 1], "scalars[1] is not an object"),
    (workflow_yaml.scalars, [SCALAR | {"line": "1"}], "line is not an integer"),
    (workflow_yaml.scalars, [SCALAR | {"column": 1.5}], "column is not an integer"),
    (workflow_yaml.scalars, [SCALAR | {"path": 1}], "path is not a string"),
    (workflow_yaml.scalars, [SCALAR | {"key": 1}], "key is not a boolean"),
    (workflow_yaml.scalars, [SCALAR | {"style": 1}], "style is not a string"),
    (workflow_yaml.scalars, [SCALAR | {"text": 1}], "text is not a string"),
)


@pytest.mark.parametrize(("read", "answer", "where"), WRONG_ANSWERS)
def test_an_answer_of_the_wrong_shape_is_refused_by_where(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    read: Callable[[Path], object],
    answer: object,
    where: str,
) -> None:
    """A yq on PATH prints the answer; the refusal names where, on the file."""
    stub = tmp_path / "yq"
    stub.write_text(f"#!/bin/sh\nprintf '%s\\n' '{json.dumps(answer)}'\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    path = tmp_path / "any.yml"
    path.write_text("a: 1\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        read(path)
    assert (refused.value.subject, str(refused.value)) == (str(path), where)


# A document or a job of the wrong shape, and where its refusal says.
WRONG_JOBS: tuple[tuple[dict[str, object], str], ...] = (
    ({"jobs": []}, "jobs is not an object"),
    ({"jobs": {"a": []}}, "jobs.a is not an object"),
)
WRONG_STEPS: tuple[tuple[dict[str, object], str], ...] = (
    ({"steps": {}}, "steps is not a list"),
    ({"steps": [{}, 1]}, "steps[1] is not an object"),
)


@pytest.mark.parametrize(("document", "where"), WRONG_JOBS)
def test_jobs_of_the_wrong_shape_are_refused_by_where(
    document: dict[str, object], where: str
) -> None:
    """`jobs` and each job are mappings."""
    with pytest.raises(decoded.UndecodableError) as refused:
        workflow_yaml.jobs(document)
    assert str(refused.value) == where


@pytest.mark.parametrize(("job", "where"), WRONG_STEPS)
def test_steps_of_the_wrong_shape_are_refused_by_where(
    job: dict[str, object], where: str
) -> None:
    """`steps` is a list, and each step a mapping."""
    with pytest.raises(decoded.UndecodableError) as refused:
        workflow_yaml.steps(job)
    assert str(refused.value) == where


def planted(tmp_path: Path, text: str) -> Path:
    """Write one workflow for a row, its line breaks as given.

    Returns:
        Its path.

    """
    path = tmp_path / "planted.yml"
    path.write_text(text, newline="")
    return path


INPUTS = "on:\n  workflow_call:\n    inputs:\n"
STEPS = "jobs:\n  j:\n    steps:\n"


@pytest.mark.parametrize(
    ("text", "want"),
    [
        pytest.param(
            f"{INPUTS}      a: # m\n        type: string\n",
            (4, 10, False, "line"),
            id="on a declaration's line",
        ),
        pytest.param(
            f"{INPUTS}      # m\n      a:\n        type: string\n",
            (4, 7, True, "line"),
            id="above a declaration",
        ),
        pytest.param(
            f"{INPUTS}      a:\n        type: string # m\n",
            (5, 22, False, "end"),
            id="on a later line of a declaration",
        ),
        pytest.param(
            f"{INPUTS}      a:\n        type: string\n        # m\n",
            (6, 9, True, "end"),
            id="under a declaration's last line",
        ),
        pytest.param(
            f"{INPUTS}      a:\n        # m\n      b:\n        type: string\n",
            (5, 9, True, "line"),
            id="under a declaration with no value",
        ),
        pytest.param(
            f"{STEPS}      # m\n      - run: x\n",
            (4, 7, True, "line"),
            id="above the first step",
        ),
        pytest.param(
            f"{STEPS}        # m\n      - run: x\n",
            (4, 9, True, "line"),
            id="above the first step, indented past it",
        ),
        pytest.param(
            f"{STEPS}      - run: x\n        # m\n      - run: y\n",
            (5, 9, True, "line"),
            id="above a later step, indented past it",
        ),
        pytest.param(
            f"{STEPS}      # m\n\n      - run: x\n",
            (4, 7, True, "blank"),
            id="parted from its step by a blank line",
        ),
        pytest.param(
            f"{STEPS}      # m\n  \n      - run: x\n",
            (4, 7, True, "blank"),
            id="parted from its step by a line of blanks",
        ),
        pytest.param(
            f"{STEPS}      - name: s\n        # m\n        run: x\n",
            (5, 9, True, "line"),
            id="inside a step",
        ),
        pytest.param(
            f"{STEPS}      - run: x\n      # m\n",
            (5, 7, True, "end"),
            id="after the last step",
        ),
        pytest.param(
            f"{STEPS}      - run: x\n\n      # m\n\n",
            (6, 7, True, "blank"),
            id="after the last step and a blank line, and before one",
        ),
        pytest.param(
            f"{STEPS}      - env:\n          # m\n          A: b\n",
            (5, 11, True, "line"),
            id="inside an env block",
        ),
        pytest.param(
            "jobs:\n  # m\n  j:\n    runs-on: x\n",
            (2, 3, True, "line"),
            id="above a job's key",
        ),
        pytest.param(
            "# m\n\njobs: {}\n", (1, 1, True, "blank"), id="at the top of the file"
        ),
        pytest.param(
            "jobs: {}\n# m", (2, 1, True, "end"), id="at the end, with no line break"
        ),
        pytest.param(
            "a:\r\n  # m\r\n  b: x\r\n", (2, 3, True, "line"), id="in a CRLF file"
        ),
        pytest.param(
            'a: "x\n  y" # m\n', (2, 6, False, "end"), id="where a value's text ends"
        ),
        pytest.param(
            "a:\n  - # m\n    b: 1\n", (2, 5, False, "line"), id="beside a lone dash"
        ),
        pytest.param(
            "a:\n  - - # m\n      b\n", (2, 7, False, "line"), id="beside two dashes"
        ),
        pytest.param(
            "a:\n  - # m\n  - b\n", (2, 5, False, "line"), id="beside an empty item"
        ),
        pytest.param(
            "--- # m\na: 1\n", (1, 5, False, "line"), id="beside the document's start"
        ),
        pytest.param(
            "a: &x # m\n  b: 1\n", (1, 7, False, "line"), id="beside a key's anchor"
        ),
        pytest.param(
            "a:\n  - &x # m\n    b: 1\n",
            (2, 8, False, "line"),
            id="beside an item's anchor",
        ),
        pytest.param("a: 1\t# m\n", (1, 6, False, "end"), id="after a tab"),
        pytest.param(
            '\ufeff"a # b": 1 # m\n',
            (1, 12, False, "end"),
            id="after a byte order mark",
        ),
        pytest.param(
            "a: &x\n  |\n  # in\nb: 1 # m\n",
            (4, 6, False, "end"),
            id="below a block under its anchor",
        ),
    ],
)
def test_a_comment_is_read_where_it_stands(
    tmp_path: Path,
    text: str,
    want: tuple[int, int, bool, Literal["blank", "line", "end"]],
) -> None:
    """Its line, its column, and what stands on the next line (#3453)."""
    line, column, whole, after = want
    assert workflow_yaml.remarks(planted(tmp_path, text)) == [
        workflow_yaml.Remark(line, column, "m", whole, after)
    ]


@pytest.mark.parametrize(
    ("written", "text"),
    [
        pytest.param("# m", "m", id="a blank"),
        pytest.param("#m", "m", id="no blank"),
        pytest.param("#   m", "m", id="blanks"),
        pytest.param("#\tm", "m", id="a tab"),
        pytest.param("# m  ", "m", id="blanks after it"),
        pytest.param("## m", "# m", id="two hashes"),
        pytest.param("# # m", "# m", id="a comment commented out"),
        pytest.param("# #m", "#m", id="one with no blank commented out"),
        pytest.param("#", "", id="nothing"),
    ],
)
def test_a_comments_text_is_one_form(tmp_path: Path, written: str, text: str) -> None:
    """Its `#` and the blanks after it are off, on its own line and after YAML."""
    path = planted(tmp_path, f"a: 1 {written}\n{written}\nb: 1\n")
    assert [
        (one.line, one.column, one.text) for one in workflow_yaml.remarks(path)
    ] == [
        (1, 6, text),
        (2, 1, text),
    ]


def test_comments_are_in_file_order_each_on_its_own_line(tmp_path: Path) -> None:
    """The same words on two nodes' lines are two comments, and so is a third's."""
    path = planted(tmp_path, "# m\na: b# # m\n# m\nc: d # m\n")
    found = workflow_yaml.remarks(path)
    assert [(one.line, one.column, one.whole) for one in found] == [
        (1, 1, True),
        (2, 7, False),
        (3, 1, True),
        (4, 6, False),
    ]


@pytest.mark.parametrize(
    ("block", "lines"),
    [
        pytest.param("|\n  # in\n  x\n# out\n", [4], id="literal"),
        pytest.param(">-\n  # in\n  x\n# out\n", [4], id="folded"),
        pytest.param("|\n\n  # in\n\n  # in\n# out\n", [6], id="blank lines in it"),
        pytest.param("|2\n    x\n  # in\n # out\n", [4], id="its first line deeper"),
        pytest.param(
            "|2\n\n    x\n  # in\n # out\n", [5], id="a blank line, then one deeper"
        ),
        pytest.param("|\n  x\n  # in\n", [], id="to the file's end"),
        pytest.param("|\n\n# out\n", [3], id="holding only blanks"),
        pytest.param("| # header\n  # in\n", [1], id="its header's own comment"),
    ],
)
def test_a_line_of_a_block_scalar_is_no_comment(
    tmp_path: Path, block: str, lines: list[int]
) -> None:
    """A script's own comments are its text; one around the block is a comment."""
    path = planted(tmp_path, f"# above\na: {block}")
    found = [one.line - 1 for one in workflow_yaml.remarks(path)]
    assert found == [0, *lines]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param('a: "x\n  # y\n  z" # m\n', id="double, over lines"),
        pytest.param("a: 'x\n  # y\n  z' # m\n", id="single, over lines"),
        pytest.param('a: "\\" # y" # m\n', id="an escaped quote in it"),
        pytest.param("a: 'it''s # y' # m\n", id="a doubled quote in it"),
        pytest.param('a: {b: "# y", c: "é # z"} # m\n', id="two on a line"),
        pytest.param('"# y": 1 # m\n', id="a key"),
        pytest.param('a: &x "# y" # m\n', id="behind an anchor"),
        pytest.param('a: !!str "x # y" # m\n', id="behind a tag"),
        pytest.param('a: &x # m\n  "x # y"\n', id="behind an anchor's comment"),
        pytest.param("a: x#y # m\n", id="inside a plain word"),
        pytest.param("a: !!str |\n  # y\n# m\n", id="a block behind a tag"),
        pytest.param("a: &x |\n  # y\n# m\n", id="a block behind an anchor"),
    ],
)
def test_a_hash_in_a_scalar_opens_no_comment(tmp_path: Path, text: str) -> None:
    """The file's one comment is `m`, whatever its values hold."""
    found = workflow_yaml.remarks(planted(tmp_path, text))
    assert [one.text for one in found] == ["m"]


@pytest.mark.parametrize(
    ("text", "left"),
    [
        pytest.param("a: 1\n... # X\n", "X", id="after the document's end"),
        pytest.param("a: [ # m\n  1]\n", "m", id="beside an opening bracket"),
        pytest.param("a: &x # m\n  {}\n", "m", id="beside a flow mapping's anchor"),
        pytest.param(
            "a:\n  b: 1\n# m\n\n      # n\n# o\n",
            "o",
            id="after one indented at the file's end",
        ),
    ],
)
def test_a_comment_yq_does_not_read_is_refused(
    tmp_path: Path, text: str, left: str
) -> None:
    """Each is one yq drops: the file is refused by name, never read on."""
    path = planted(tmp_path, text)
    with pytest.raises(decoded.UndecodableError) as refused:
        workflow_yaml.remarks(path)
    assert (refused.value.subject, str(refused.value)) == (
        str(path),
        f"its comments and yq's differ: ['{left}'] only in the text, [] only in yq's",
    )


@pytest.mark.parametrize(
    ("text", "want"),
    [
        pytest.param(
            f"{STEPS}      - run: x\n",
            [(4, 7, "jobs/j/steps"), (4, 7, "jobs/j/steps/0")],
            id="a step at its dash",
        ),
        pytest.param(
            f"{STEPS}      -   run: x\n",
            [(4, 7, "jobs/j/steps"), (4, 7, "jobs/j/steps/0")],
            id="a step spaced from its dash",
        ),
        pytest.param(
            f"{STEPS}      -\n# one -\n        run: x\n",
            [(4, 7, "jobs/j/steps"), (4, 7, "jobs/j/steps/0")],
            id="a step two lines below its dash",
        ),
        pytest.param(
            f"{STEPS}      -\n        run: x\n",
            [(4, 7, "jobs/j/steps"), (4, 7, "jobs/j/steps/0")],
            id="a step below its dash",
        ),
        pytest.param("-\n  a: x\n", [(1, 1, "0")], id="at the file's first line"),
        pytest.param(
            f"{STEPS.removesuffix('\n')} [{{run: x}}]\n",
            [(3, 12, "jobs/j/steps"), (3, 13, "jobs/j/steps/0")],
            id="a step in flow style",
        ),
        pytest.param(
            f"{STEPS.removesuffix('\n')} [\n  # - -\n  {{run: x}}]\n",
            [(3, 12, "jobs/j/steps"), (5, 3, "jobs/j/steps/0")],
            id="a step in flow style, on a line of its own",
        ),
        pytest.param(
            f"{STEPS.removesuffix('\n')} &s\n      - run: x\n",
            [(3, 12, "jobs/j/steps"), (4, 7, "jobs/j/steps/0")],
            id="a step of an anchored list",
        ),
        pytest.param(
            f"{STEPS.removesuffix('\n')} !!seq\n      - run: x\n",
            [(3, 12, "jobs/j/steps"), (4, 7, "jobs/j/steps/0")],
            id="a step of a tagged list",
        ),
        pytest.param(
            "? a\n: - x\n",
            [(2, 3, "a"), (2, 3, "a/0")],
            id="an item of a value written with its own colon",
        ),
    ],
)
def test_a_step_stands_at_its_dash(
    tmp_path: Path, text: str, want: list[tuple[int, int, str]]
) -> None:
    """The column of the `-`, and its line where the step starts below it."""
    held = {path for _line, _column, path in want}
    found = [
        (one.line, one.column, one.path)
        for one in workflow_yaml.nodes(planted(tmp_path, text))
        if one.path in held and not one.key
    ]
    assert found == want


def test_a_key_and_its_value_are_two_nodes(tmp_path: Path) -> None:
    """Each where it is written, an item of a list in a list at its own dash."""
    node = workflow_yaml.Node
    path = planted(tmp_path, "a:\n  - - x\n")
    assert workflow_yaml.nodes(path) == [
        node(1, 1, "a", key=True),
        node(2, 3, "a", key=False),
        node(2, 3, "a/0", key=False),
        node(2, 5, "a/0/0", key=False),
    ]


def test_an_item_of_nothing_is_at_its_dash(tmp_path: Path) -> None:
    """It is placed at the character after the `-`, which is no blank."""
    found = workflow_yaml.nodes(planted(tmp_path, "a:\n    -\n    - x\n"))
    assert [(one.line, one.column) for one in found] == [(1, 1), (2, 5), (2, 5), (3, 5)]


def test_every_uses_is_one_record(tmp_path: Path) -> None:
    """A job's, a step's, a quoted key, flow style and an alias, each placed."""
    path = planted(
        tmp_path,
        "jobs:\n"
        "  called:\n"
        "    uses: $/.github/workflows/x.yml\n"
        "    secrets: inherit\n"
        f"{STEPS.removeprefix('jobs:\n')}"
        "      - name: s\n"
        '        "uses": &a a/b/c@1111 # v1.2.3\n'
        "        with: {cache: false, uses: input}\n"
        "      - {uses: d/e@2@3, with: {x: one}}\n"
        "      - uses: *a\n"
        "      - run: echo\n",
    )
    use = workflow_yaml.Uses
    found = workflow_yaml.uses(path)
    assert found == [
        use(
            3,
            3,
            "jobs/called",
            "$/.github/workflows/x.yml",
            "",
            "    uses: $/.github/workflows/x.yml",
            {"uses": "$/.github/workflows/x.yml", "secrets": "inherit"},
        ),
        use(
            8,
            7,
            "jobs/j/steps/0",
            "a/b/c@1111",
            "v1.2.3",
            '        "uses": &a a/b/c@1111 # v1.2.3',
            {
                "name": "s",
                "uses": "a/b/c@1111",
                "with": {"cache": False, "uses": "input"},
            },
        ),
        use(
            10,
            10,
            "jobs/j/steps/1",
            "d/e@2@3",
            "",
            "      - {uses: d/e@2@3, with: {x: one}}",
            {"uses": "d/e@2@3", "with": {"x": "one"}},
        ),
        use(
            11,
            11,
            "jobs/j/steps/2",
            "a/b/c@1111",
            "",
            "      - uses: *a",
            {"uses": "a/b/c@1111"},
        ),
    ]
    assert [one.pin for one in found] == ["", "1111", "2@3", "1111"]


@pytest.mark.parametrize(
    ("written", "line", "comment"),
    [
        pytest.param("&a # n\n          a/b@c # #v", 5, "#v", id="under its anchor"),
        pytest.param("&a # n\n          a/b@c", 5, "", id="its anchor's comment"),
        pytest.param('"a/\\\n          b@c" # #v', 4, "#v", id="over two lines"),
        pytest.param("!!str >- # #v\n          a/b@c", 4, "#v", id="a tagged block"),
    ],
)
def test_a_uses_stands_where_its_reference_opens(
    tmp_path: Path, written: str, line: int, comment: str
) -> None:
    """Its own line, not its anchor's; the comment is its last line's."""
    text = f"{STEPS}      - uses: {written}\n"
    [one] = workflow_yaml.uses(planted(tmp_path, text))
    assert (one.reference, one.line, one.comment, one.written) == (
        "a/b@c",
        line,
        comment,
        text.splitlines()[line - 1],
    )


def test_a_uses_that_names_nothing_is_its_own_line(tmp_path: Path) -> None:
    """The key below it is no part of it."""
    text = f"{STEPS}      - uses: !!str\n        'name': x\n"
    [one] = workflow_yaml.uses(planted(tmp_path, text))
    assert (one.reference, one.line) == ("", 4)


def test_a_step_that_is_an_alias_has_its_anchors_uses(tmp_path: Path) -> None:
    """`- *s` runs the action too: a record of its own, on the anchor's line."""
    path = planted(tmp_path, f"{STEPS}      - &s\n        uses: a/b@c\n      - *s\n")
    assert [(one.path, one.line) for one in workflow_yaml.uses(path)] == [
        ("jobs/j/steps/0", 5),
        ("jobs/j/steps/1", 5),
    ]


def test_an_actions_uses_is_read(tmp_path: Path) -> None:
    """A composite action's steps are under `runs`."""
    path = planted(tmp_path, "runs:\n  steps:\n    - uses: a/b@c\n")
    assert [one.path for one in workflow_yaml.uses(path)] == ["runs/steps/0"]


def test_a_uses_that_no_job_or_step_holds_is_left_out(tmp_path: Path) -> None:
    """The file's own key, a job's strategy, a mapping beside `jobs`: none."""
    path = planted(
        tmp_path,
        "uses: a/b@top\n"
        "on:\n  workflow_call: {uses: a/b@event}\n"
        "jobs:\n  j:\n    strategy: {uses: a/b@deeper}\n",
    )
    assert workflow_yaml.uses(path) == []


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="empty"),
        pytest.param("- uses: a/b@c\n- steps: [{uses: a/b@c}]\n", id="a list"),
        pytest.param("spec:\n  steps:\n    - uses: a/b@c\n", id="another tool's"),
        pytest.param("- uses: a/b@c\n---\nb: 1\n", id="several documents"),
    ],
)
def test_a_file_that_is_no_workflow_has_no_uses(tmp_path: Path, text: str) -> None:
    """Any YAML file can be asked, where document() refuses all but the third."""
    assert workflow_yaml.uses(planted(tmp_path, text)) == []


def test_a_file_yq_cannot_parse_has_its_uses_refused(tmp_path: Path) -> None:
    """Never read as a file that has none."""
    path = planted(tmp_path, "jobs: [\n")
    with pytest.raises(decoded.UndecodableError, match="did not find") as refused:
        workflow_yaml.uses(path)
    assert refused.value.subject == str(path)


def test_a_workflow_of_several_documents_is_refused(tmp_path: Path) -> None:
    """Whichever document it is, as `document()` refuses the file."""
    path = planted(tmp_path, "a: 1\n---\nruns:\n  steps: []\n---\nb: 1\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        workflow_yaml.uses(path)
    assert (refused.value.subject, str(refused.value)) == (
        str(path),
        "holds 3 YAML documents, and a workflow or an action is one",
    )


@pytest.mark.parametrize(
    "read",
    [
        workflow_yaml.document,
        workflow_yaml.runs,
        workflow_yaml.remarks,
        workflow_yaml.nodes,
        workflow_yaml.scalars,
    ],
)
def test_every_other_reader_takes_one_document(
    tmp_path: Path, read: Callable[[Path], object]
) -> None:
    """Refused in words that say what is wrong, on the file."""
    path = planted(tmp_path, "jobs: {}\n---\njobs: {}\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        read(path)
    assert (refused.value.subject, str(refused.value)) == (
        str(path),
        "holds 2 YAML documents, and a workflow or an action is one",
    )


@pytest.mark.parametrize(
    ("written", "comment"),
    [
        ("# v1.2.3", "v1.2.3"),
        ("#v1.2.3", "v1.2.3"),
        ("#  v1.2.3 ", "v1.2.3"),
        ("# #v1.2.3", "#v1.2.3"),
        ("# #", "#"),
        ("#", ""),
        ("", ""),
    ],
)
def test_a_uses_carries_its_comments_text_and_its_line(
    tmp_path: Path, written: str, comment: str
) -> None:
    """The comment in its one form, and the line as the file holds it."""
    path = planted(tmp_path, f"{STEPS}      - uses: a/b@c {written}\n")
    assert [(one.comment, one.written) for one in workflow_yaml.uses(path)] == [
        (comment, f"      - uses: a/b@c {written}")
    ]


def test_every_scalar_is_its_text_and_line(tmp_path: Path) -> None:
    """A key, a number as written, a block on its header's line; no comment."""
    path = planted(tmp_path, "a: 1.10 # c\nb:\n  - |\n    x\n    y\n  - 'q'\n")
    scalar = workflow_yaml.Scalar
    assert workflow_yaml.scalars(path) == [
        scalar(1, "a", key=True, style="", text="a"),
        scalar(1, "a", key=False, style="", text="1.10"),
        scalar(2, "b", key=True, style="", text="b"),
        scalar(3, "b/0", key=False, style="literal", text="x\ny\n"),
        scalar(6, "b/1", key=False, style="single", text="q"),
    ]


@pytest.mark.parametrize(
    ("written", "line", "style", "text"),
    [
        pytest.param("&x\n  |\n  v", 2, "literal", "v\n", id="under its anchor"),
        pytest.param("!!str >-\n  v", 1, "folded", "v", id="folded, behind a tag"),
        pytest.param("!!str 'v'", 1, "single", "v", id="single, behind a tag"),
        pytest.param('!!str "v"', 1, "double", "v", id="double, behind a tag"),
        pytest.param("!!str v", 1, "", "v", id="plain, behind a tag"),
        pytest.param("&x\n  v", 2, "", "v", id="plain, under its anchor"),
        pytest.param("&x # c\n'b': 1", 1, "", "", id="nothing behind an anchor"),
        pytest.param("!!str\n'b': 1", 1, "", "", id="nothing behind a tag"),
        pytest.param("&x\n  ''", 2, "single", "", id="an empty string"),
    ],
)
def test_a_scalar_is_read_past_its_anchor_and_its_tag(
    tmp_path: Path, written: str, line: int, style: str, text: str
) -> None:
    """The line and the style of what it holds, where yq gives neither."""
    found = workflow_yaml.scalars(planted(tmp_path, f"a: {written}\n"))[1]
    assert found == workflow_yaml.Scalar(line, "a", key=False, style=style, text=text)


def test_an_empty_file_has_no_scalar(tmp_path: Path) -> None:
    """The null yq reads in it stands on no line."""
    assert workflow_yaml.scalars(planted(tmp_path, "")) == []


@pytest.mark.parametrize(
    ("document", "want"),
    [
        pytest.param({"on": "push"}, {"push": {}}, id="one event"),
        pytest.param(
            {"on": ["push", "workflow_call"]},
            {"push": {}, "workflow_call": {}},
            id="a list",
        ),
        pytest.param(
            {"on": {"push": None, "schedule": [1]}},
            {"push": {}, "schedule": [1]},
            id="a mapping",
        ),
        pytest.param({"runs": {}}, {}, id="an action"),
        pytest.param({"on": None}, {}, id="no value"),
    ],
)
def test_events_are_what_on_names(
    document: dict[str, object], want: dict[str, object]
) -> None:
    """Each of the three forms, and a file with no `on`."""
    assert workflow_yaml.events(document) == want


@pytest.mark.parametrize(
    ("stated", "want"),
    [
        pytest.param(
            {"id-token": "write", "contents": "none"},
            {"id-token": "write", "contents": "none"},
            id="a mapping",
        ),
        pytest.param({}, {}, id="nothing granted"),
        pytest.param(None, {}, id="no value"),
    ],
)
def test_a_job_holds_its_own_grants_or_the_workflow_s_where_it_states_none(
    stated: object, want: dict[str, str]
) -> None:
    """`{}` and no value grant nothing: the job does not take the workflow's."""
    assert list(
        workflow_yaml.held({
            "permissions": {"packages": "write"},
            "jobs": {"b": {"permissions": stated}, "a": {"runs-on": "x"}},
        }).items()
    ) == [("b", want), ("a", {"packages": "write"})]


def test_a_job_and_a_workflow_that_state_none_are_refused_by_the_job_s_name() -> None:
    """The file does not say what the job holds, whatever the job before it says."""
    with pytest.raises(decoded.UndecodableError) as refused:
        workflow_yaml.held({"jobs": {"a": {"permissions": {}}, "b": {}}})
    assert str(refused.value) == (
        "jobs.b states no permissions, and neither does the workflow"
    )


def test_a_workflow_with_no_job_holds_nothing() -> None:
    """Whatever its own `permissions` grant."""
    assert workflow_yaml.held({"permissions": "write-all"}) == {}


@pytest.mark.parametrize(
    ("shorthand", "want"),
    [
        pytest.param(
            "write-all",
            {"contents": "write", "id-token": "write", "vulnerability-alerts": "read"},
            id="write-all",
        ),
        pytest.param(
            "read-all",
            {"contents": "read", "id-token": None, "vulnerability-alerts": "read"},
            id="read-all",
        ),
    ],
)
def test_a_shorthand_is_the_scopes_it_grants(
    shorthand: str, want: dict[str, str | None]
) -> None:
    """A scope of each kind: `id-token` has no `read`, an alert no `write`."""
    grants = workflow_yaml.held({"jobs": {"a": {"permissions": shorthand}}})["a"]
    assert {scope: grants.get(scope) for scope in want} == want


@pytest.mark.parametrize(
    ("job", "want"),
    [
        pytest.param(
            {"runs-on": "ubuntu-26.04"},
            workflow_yaml.RunsOn(None, ["ubuntu-26.04"]),
            id="a label",
        ),
        pytest.param(
            {"runs-on": ["self-hosted", "x64"]},
            workflow_yaml.RunsOn(None, ["self-hosted", "x64"]),
            id="a list",
        ),
        pytest.param(
            {"runs-on": {"group": "g", "labels": "x64"}},
            workflow_yaml.RunsOn("g", ["x64"]),
            id="a group and a label",
        ),
        pytest.param(
            {"runs-on": {"labels": ["a", "b"]}},
            workflow_yaml.RunsOn(None, ["a", "b"]),
            id="labels and no group",
        ),
        pytest.param(
            {"runs-on": {"group": "g"}},
            workflow_yaml.RunsOn("g", []),
            id="a group and no label",
        ),
        pytest.param({"runs-on": None}, workflow_yaml.RunsOn(None, []), id="no value"),
        pytest.param({"uses": "./x.yml"}, None, id="a caller"),
    ],
)
def test_runs_on_names_its_labels_in_every_form(
    job: dict[str, object], want: workflow_yaml.RunsOn | None
) -> None:
    """A string, a list, a group and labels, and a job with none."""
    assert workflow_yaml.runs_on(job) == want


@pytest.mark.parametrize(
    ("read", "where"),
    [
        pytest.param(
            lambda: workflow_yaml.events({"on": 1}), "on is not an object", id="on"
        ),
        pytest.param(
            lambda: workflow_yaml.held({"permissions": "write", "jobs": {"a": {}}}),
            "permissions is not an object",
            id="permissions",
        ),
        pytest.param(
            lambda: workflow_yaml.held({
                "jobs": {"a": {"permissions": {"contents": True}}}
            }),
            "permissions.contents is not a string",
            id="a level",
        ),
        pytest.param(
            lambda: workflow_yaml.runs_on({"runs-on": 1}),
            "runs-on is not a list",
            id="runs-on",
        ),
        pytest.param(
            lambda: workflow_yaml.runs_on({"runs-on": ["a", 1]}),
            "runs-on[1] is not a string",
            id="a label",
        ),
        pytest.param(
            lambda: workflow_yaml.runs_on({"runs-on": {"group": 1}}),
            "runs-on.group is not a string",
            id="a group",
        ),
        pytest.param(
            lambda: workflow_yaml.runs_on({"runs-on": {"labels": 1}}),
            "runs-on.labels is not a list",
            id="labels",
        ),
    ],
)
def test_a_value_of_the_wrong_shape_is_refused_by_where(
    read: Callable[[], object], where: str
) -> None:
    """Never read as a workflow that names nothing."""
    with pytest.raises(decoded.UndecodableError) as refused:
        read()
    assert str(refused.value) == where


def test_a_mapping_is_written_as_block_yaml() -> None:
    """Keys in order, each value plain or quoted as it needs, a nest indented."""
    text = workflow_yaml.block({
        "with": {
            "text": "a,b",
            "marked": "a: b # c",
            "flag": True,
            "word": "true",
            "number": 15,
            "digits": "15",
            "empty": "",
        }
    })
    assert text == (
        "with:\n"
        "  text: a,b\n"
        "  marked: 'a: b # c'\n"
        "  flag: true\n"
        '  word: "true"\n'
        "  number: 15\n"
        '  digits: "15"\n'
        '  empty: ""\n'
    )


def test_a_long_string_is_folded_onto_its_own_line() -> None:
    """Past 80 characters a value leaves its key's line; at 80 it stays."""
    at, past = "x" * 80, "y" * 81
    assert workflow_yaml.block({"at": at, "past": past}) == (
        f"at: {at}\npast: >-\n  {past}\n"
    )


def test_a_yq_that_answers_nothing_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A yq on PATH that ends well and prints no document."""
    stub = tmp_path / "yq"
    stub.write_text("#!/bin/sh\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    path = planted(tmp_path, "a: 1\n")
    with pytest.raises(decoded.UndecodableError, match=r"^holds 0 YAML") as refused:
        workflow_yaml.document(path)
    assert refused.value.subject == str(path)


@pytest.mark.parametrize(
    ("says", "said"),
    [
        ("echo no such style >&2; ", "no such style"),
        ("printf 'bad \\377' >&2; ", "bad \\xff"),
        ("", "yq exited 3"),
    ],
)
def test_a_yq_that_cannot_write_the_mapping_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, says: str, said: str
) -> None:
    """A yq on PATH that fails: its words, or its status; never an empty block."""
    stub = tmp_path / "yq"
    stub.write_text(f"#!/bin/sh\n{says}exit 3\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(decoded.UndecodableError) as refused:
        workflow_yaml.block({"a": 1})
    assert (refused.value.subject, str(refused.value)) == ("", said)


def test_a_block_that_is_not_utf8_is_refused() -> None:
    """What yq writes is read by the belt's one rule (#3679)."""
    with (
        answering(lambda _: Answer(out=b"\xff")),
        pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "),
    ):
        workflow_yaml.block({"a": 1})
