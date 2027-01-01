"""msrv_lint.py's walk, whatever cargo and mise answer for each workspace.

The property of `test_msrv_lint.py`'s fixed rows (#3666), over generated
trees of workspaces. cargo and mise answer in this process
(tests/support/answering.py). What a workspace's plan is, and which roots a
tree has, are `prop_msrv_plan.py`'s and `prop_rust_workspaces.py`'s: here
they are drawn.

- V: every root is run, past a red one, and the command ends with the first
  red root's status: cargo's own where cargo ended red, 1 for an account
  that is no JSON object or no plan. Each group of a root that has a plan is
  compiled once, at its toolchain, with the gate's features or its own
  major's, and as cargo-fuzz builds it where it is a harness.
- V: with no Cargo.toml tracked nothing is asked; with no pins, or no roots,
  no cargo runs and each is a finding.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from dataclasses import dataclass

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import findings, msrv_lint, msrv_plan, pgrx_env, rust_task, rust_workspaces
from tests.support import git_lists
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.prop_cargo_metadata import WORKSPACES, Workspace

RED = st.sampled_from([0, 0, 0, 0, 0, 1, 101])
CHECK = st.builds(
    msrv_plan.Check,
    toolchain=st.sampled_from(["1.85.0", "1.90.1"]),
    specs=st.lists(st.sampled_from(["a@1", "b@2", "c@3"]), min_size=1, unique=True).map(
        tuple
    ),
    major=st.none() | st.none() | st.integers(14, 18),
    harness=st.booleans(),
)


@dataclass
class Root:
    """One workspace: how each step over it ends."""

    workspace: Workspace
    fetch: int
    # What cargo prints in place of its account.
    account: Answer | None
    # None for a workspace the rule refuses.
    plan: list[tuple[msrv_plan.Check, int]] | None
    # How readying the machine for the extensions ends.
    register: int

    @property
    def readies(self) -> bool:
        """Whether the machine is readied for an extension of its plan."""
        if self.fetch or self.account or self.plan is None:
            return False
        return any(check.major for check, _ in self.plan)

    @property
    def status(self) -> int:
        """The status of the first step that is red, 0 for none."""
        if self.fetch:
            return self.fetch
        if self.account:
            return self.account.status or 1
        if self.plan is None:
            return 1
        steps = [self.register if self.readies else 0, *(red for _, red in self.plan)]
        return next((red for red in steps if red), 0)

    @property
    def groups(self) -> int:
        """How many groups are compiled: all of the plan's, or none."""
        if self.fetch or self.account or (self.readies and self.register):
            return 0
        return len(self.plan or [])

    def __post_init__(self) -> None:
        """Take the plan's groups, for cargo to compile one after another."""
        self.left = [*(self.plan or [])]


def counted(roots: list[Root]) -> str:
    """Say what a green run compiled, as the command says it.

    Returns:
        How its closing line opens.

    """
    groups = sum(root.groups for root in roots)
    return f"{groups} declared minimum(s) compiled" if groups else "no member publishes"


ROOT = st.builds(
    Root,
    workspace=WORKSPACES,
    fetch=RED,
    account=st.sampled_from([
        *[None] * 5,
        Answer(101),
        Answer(0, b"[]"),
        Answer(0, b"\xff"),
        Answer(0, b"{"),
    ]),
    plan=st.lists(st.tuples(CHECK, RED), max_size=3)
    | st.lists(st.tuples(CHECK, RED), min_size=1, max_size=3)
    | st.none(),
    register=RED,
)


@dataclass
class Tree:
    """The workspaces by their manifests, and the tools and steps over them."""

    roots: dict[str, Root]
    # Whether a Cargo.toml is tracked, and how mise ends where it lists the pins.
    tracked: bool
    pins: int
    # The feature flags every crate without a major is compiled with.
    features: list[str]

    def answer(self, call: Call) -> Answer:
        """Answer for git, mise and cargo.

        Returns:
            What each prints, and how it ends.

        """
        if call.program == "git":
            return git_lists.listed(call, ["Cargo.toml"] if self.tracked else [])
        if call.program == "mise":
            assert call.argv == ["mise", "ls", "rust", "--json"]
            return Answer(self.pins, b"[]")
        root = self.roots[call.after("--manifest-path")]
        if call.argv[1] == "fetch":
            return Answer(root.fetch)
        if call.argv[1] == "metadata":
            assert call.argv[-1] == "--all-features"
            document = json.dumps(root.workspace.document()).encode()
            return root.account or Answer(out=document)
        if call.argv[1] == "tree":
            return Answer(out=self.built(call, root).encode())
        return self.compile(call, root)

    def flags(self, major: int | None) -> list[str]:
        """Name the features a crate built at a major is compiled with.

        Returns:
            Its major's alone, or the gate's where it has none.

        """
        if major is None:
            return self.features
        return ["--no-default-features", "--features", f"pg{major}"]

    def built(self, call: Call, root: Root) -> str:
        """Write what `cargo tree` prints for the member it is asked for.

        Returns:
            The text.

        """
        (member,) = [p for p in root.workspace.members if p.spec == call.after("-p")]
        flags = self.flags(member.majors[-1] if member.majors else None)
        assert call.argv[-len(flags) :] == flags
        return root.workspace.tree([member], "normal,build", "all")

    def compile(self, call: Call, root: Root) -> Answer:
        """Compile the group cargo is asked for, one the plan has left.

        Returns:
            How it ends.

        """
        check, red = root.left.pop(0)
        named = [word for spec in check.specs for word in ("-p", spec)]
        asked = ["cargo", "check", "--locked", *call.argv[3:5]]
        assert call.argv == [*asked, *self.flags(check.major), *named]
        assert call.env["RUSTUP_TOOLCHAIN"] == check.toolchain
        assert ("RUSTFLAGS" in call.env) is check.harness
        assert call.env.get("MAJOR") == (check.major and str(check.major))
        return Answer(red)

    def checks(self, inputs: msrv_plan.Inputs, _: object) -> msrv_plan.Plan:
        """Give a workspace's plan, or refuse it.

        Returns:
            The plan.

        Raises:
            findings.RefusedError: it has none.

        """
        assert inputs.listing == b"[]"
        root = self.roots[inputs.root]
        for member in root.workspace.members:
            built = root.workspace.built([member], "normal,build", "all")
            assert inputs.tree(member.spec).total() == len(built)
        plan = root.plan
        if plan is None:
            raise findings.RefusedError("no plan", subject=inputs.root)
        return msrv_plan.Plan(tuple(check for check, _ in plan))

    def register(self, majors: list[int]) -> tuple[int, dict[str, str]]:
        """Ready the machine for the extensions of the next root that has any.

        Returns:
            How it ends, and nothing to correct.

        """
        root = self.registering.pop(0)
        assert majors == sorted({
            p.majors[-1] for p in root.workspace.members if p.majors
        })
        return root.register, {}

    def __post_init__(self) -> None:
        """Name the roots whose plan compiles an extension, in order."""
        self.registering = [root for root in self.roots.values() if root.readies]


@given(
    roots=st.lists(ROOT, max_size=3),
    tracked=st.sampled_from([True, True, True, True, False]),
    pins=st.sampled_from([0, 0, 0, 0, 3]),
    placed=st.sampled_from([True, True, True, True, False]),
    features=st.sampled_from(["", "--features x,y"]),
)
def test_every_workspace_is_compiled_or_red(
    *, roots: list[Root], tracked: bool, pins: int, placed: bool, features: str
) -> None:
    """The first red one's status, and every group of the others compiled."""
    named = {f"r{index}/Cargo.toml": root for index, root in enumerate(roots)}
    tree = Tree(named, tracked, pins, features.split() or ["--all-features"])

    def resolved() -> list[str]:
        if not placed:
            raise ExceptionGroup("no roots", [findings.RefusedError("no root")])
        return [*named]

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(rust_workspaces, "resolved", resolved)
        patched.setattr(msrv_plan, "checks", tree.checks)
        patched.setattr(rust_task, "register", tree.register)
        patched.setattr(pgrx_env, "major_env", lambda major, _: {"MAJOR": major})
        with answering(tree.answer, CLIPPY_FEATURES=features) as tools:
            said = ended(msrv_lint.TASK, lambda: msrv_lint.main([]))
    cargo = [call.argv[1] for call in tools.calls if call.program == "cargo"]
    if not tracked:
        assert (said.status, tools.programs()) == (0, ["git"])
    elif pins or not placed:
        assert said.status != 0
        assert cargo == []
        assert ("no root" in said.err) is not placed
        assert ("mise ls rust --json exited" in said.err) is bool(pins)
    else:
        assert said.status == next((r.status for r in roots if r.status), 0)
        assert cargo.count("fetch") == len(roots)
        assert cargo.count("check") == sum(r.groups for r in roots)
        assert all(not r.left for r in roots if r.groups)
        assert said.status or (f"{msrv_lint.TASK}: {counted(roots)}" in said.out)
