"""prepare_release.py, on any plan stele writes.

The properties of `test_prepare_release.py`'s fixed rows (#3649):

- V: a plan that releases is stated whole, version, base and path, and a
  plan that does not as `release=false`; the branch is stated on both. A
  stele that refuses, a cargo that fails and a tracked `--next.sql` stub
  each end the step with nothing stated as released.
- V: stele is told the burned tags of the tree and of the forge, each
  once and in version order, and the lockfile where one is tracked.
- R: any document ends in a status and the belt's words, never with
  another exception.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, workflow_command
from belt.release import prepare_release
from tests.support import answering, git_lists
from tests.support.ended import Ended, ended
from tests.support.prop_json import JSON
from tests.support.workflow_command import read_back

TASK = "prepare-release"
REPO = "org/repo"
VERSION = st.from_regex(r"[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,2}", fullmatch=True)
TAGS = st.lists(VERSION.map("v{}".format), max_size=4)
PATHS = st.lists(st.from_regex(r"[a-z]{1,6}(/[a-z.]{1,6})?", fullmatch=True))


class Tree(NamedTuple):
    """What the step finds, and how each tool it starts ends."""

    # The tags `.burned-tags` holds; None for no such file.
    recorded: list[str] | None = None
    # BURNED_TAGS, as the step before it writes it; None for unset.
    burned: str | None = None
    locked: bool = False
    stubs: tuple[str, ...] = ()
    stele: int = 0
    offline: int = 0
    online: int = 0


class Run(NamedTuple):
    """How a run ended, what it stated and what it started."""

    said: Ended
    outputs: list[tuple[str, str]]
    calls: list[list[str]]
    record: list[str] | None


def ran(plan: bytes, tree: Tree) -> Run:
    """Run the step over a tree, stele writing `plan`.

    Returns:
        The run; its plan's path is spelled `<plan>` in the outputs.

    """

    def answer(call: answering.Call) -> answering.Answer | None:
        match call.argv:
            case ["git", "--literal-pathspecs", *_, "Cargo.lock"]:
                return git_lists.holds(call, tracked=tree.locked)
            case ["git", "ls-files", "-z", "--", "*--next.sql"]:
                return git_lists.listed(call, tree.stubs)
            case ["stele", "derive", "release-plan", *_, "--out", out]:
                if tree.stele == 0:
                    Path(out).write_bytes(plan)
                return answering.Answer(tree.stele)
            case ["cargo", "update", "--workspace", "--offline"]:
                return answering.Answer(tree.offline)
            case ["cargo", "update", "--workspace"]:
                return answering.Answer(tree.online)
            case _:
                return None

    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
        answering.answering(answer) as tools,
    ):
        root = Path(scratch)
        burned, outputs = root / ".burned-tags", root / "outputs"
        if tree.recorded is not None:
            burned.write_text("".join(f"{tag}\n" for tag in tree.recorded))
        patched.chdir(root)
        patched.setenv("GITHUB_REPOSITORY", REPO)
        patched.setenv("RUNNER_TEMP", scratch)
        patched.setenv("GITHUB_OUTPUT", str(outputs))
        if tree.burned is None:
            patched.delenv("BURNED_TAGS", raising=False)
        else:
            patched.setenv("BURNED_TAGS", tree.burned)
        said = ended(TASK, lambda: prepare_release.main([]))
        stated = outputs.read_bytes().decode() if outputs.is_file() else ""
        record = decoded.lines(burned.read_text()) if burned.is_file() else None
    where = str(root / "release-plan.json")
    return Run(
        said,
        [(name, value.replace(where, "<plan>")) for name, value in read_back(stated)],
        [call.argv for call in tools.calls],
        record,
    )


STATUS = st.sampled_from([0, 0, 0, 1, 3])
TREE = st.builds(
    Tree,
    recorded=st.none() | TAGS,
    burned=st.none() | TAGS.map(",".join),
    locked=st.booleans(),
    stubs=st.sampled_from([(), (), ("sql/a--1.0.0--next.sql",)]),
    stele=STATUS,
    offline=STATUS,
    online=STATUS,
)


# A lockfile cargo refreshes neither offline nor online.
UNLOCKED = Tree(locked=True, offline=1, online=3)


# V: what the plan says is what the step states, and nothing else is.
@given(
    tree=TREE,
    releases=st.booleans(),
    version=VERSION | st.text(),
    base=st.none() | VERSION | st.text(),
    additions=PATHS,
)
@example(tree=UNLOCKED, releases=True, version="1.0.1", base="1.0.0", additions=[])
@example(tree=Tree(), releases=True, version="\n", base=None, additions=[])
def test_the_step_states_the_plan(
    *,
    tree: Tree,
    releases: bool,
    version: str,
    base: str | None,
    additions: list[str],
) -> None:
    """Every ending: refused, nothing, a failed lock, a stub, a release."""
    plan: dict[str, object] = {"release": releases, "commit": {"additions": additions}}
    if releases:
        plan["version"] = version
    if base is not None:
        plan["base"] = base
    run = ran(json.dumps(plan).encode(), tree)
    branch = ("branch", "release/next")
    cargo = (tree.online if tree.offline else 0) if tree.locked else 0
    if tree.stele:
        assert (run.said.status, run.outputs) == (tree.stele, [])
    elif not releases:
        assert (run.said.status, run.outputs) == (0, [branch, ("release", "false")])
        assert run.said.out == "nothing to release\n"
    elif cargo:
        assert (run.said.status, run.outputs) == (cargo, [branch])
    elif tree.stubs:
        assert (run.said.status, run.outputs) == (1, [branch])
        assert f"Delete: {tree.stubs[0]}\n" in run.said.err
    else:
        assert run.said.status == 0
        assert run.outputs == [
            branch,
            ("release", "true"),
            ("version", version),
            ("current", base or ""),
            ("plan", "<plan>"),
        ]
        # Each statement is one line, whatever the plan's words hold.
        stated = [
            f"current: {base or '<no tag yet>'}",
            f"next:    {version}",
            f"prepared {version} ({' '.join(additions)})",
        ]
        assert run.said.out == "".join(
            f"{workflow_command.plain(line)}\n" for line in stated
        )


def numbers(tag: str) -> list[int]:
    """Read a tag's version.

    Returns:
        Its numbers.

    """
    return [int(part) for part in tag.removeprefix("v").split(".")]


# V: the plan is derived over every burn anyone knows of.
@given(TREE)
def test_stele_is_told_the_burns_and_the_lockfile(tree: Tree) -> None:
    """The record is the union, in version order, only where the forge says one."""
    run = ran(b'{"release": false}', tree)
    recorded, burned = tree.recorded, tree.burned
    if burned:
        both = {*(recorded or []), *burned.split(",")}
        assert run.record is not None
        assert len(run.record) == len(both)
        assert set(run.record) == both
        assert run.record == sorted(run.record, key=numbers)
    else:
        assert run.record == recorded
    asked = next(argv for argv in run.calls if argv[0] == "stele")
    also = [
        *(["Cargo.lock"] if tree.locked else []),
        *([".burned-tags"] if run.record is not None else []),
    ]
    assert asked[asked.index("--also") + 1] == ",".join(also)
    if run.record:
        assert asked[asked.index("--unpublished") + 1] == ",".join(run.record)
    else:
        assert "--unpublished" not in asked


PLAN: st.SearchStrategy[object] = st.fixed_dictionaries(
    {"release": st.booleans() | JSON},
    optional={
        "version": VERSION | JSON,
        "base": VERSION | JSON,
        "commit": st.fixed_dictionaries({"additions": PATHS | st.lists(JSON) | JSON})
        | JSON,
    },
)


# R: any document stele leaves is stated or refused by name.
@given((PLAN | JSON).map(json.dumps).map(str.encode) | st.binary())
def test_any_plan_ends_by_name(plan: bytes) -> None:
    """A refusal has words; a plan that is none states no release."""
    run = ran(plan, Tree())
    assert run.said.status in {0, 1}
    assert bool(run.said.err) == bool(run.said.status)
    if ("release", "true") not in run.outputs and not run.said.status:
        assert run.outputs == [("branch", "release/next"), ("release", "false")]
