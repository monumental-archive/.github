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


@dataclass(frozen=True)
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
    def status(self) -> int:
        """The status of the first step that is red, 0 for none."""
        if self.fetch:
            return self.fetch
        if self.account:
            return self.account.status or 1
        if self.plan is None:
            return 1
        if self.register and any(check.major for check, _ in self.plan):
            return self.register
        return next((red for _, red in self.plan if red), 0)

    @property
    def compiled(self) -> list[msrv_plan.Check]:
        """The groups that are compiled: all of the plan's, or none."""
        if self.fetch or self.account or self.plan is None:
            return []
        if self.register and any(check.major for check, _ in self.plan):
            return []
        return [check for check, _ in self.plan]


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


@given(
    roots=st.lists(ROOT, max_size=3) | st.none(),
    tracked=st.sampled_from([True, True, True, True, False]),
    pins=st.sampled_from([0, 0, 0, 0, 3]),
    features=st.sampled_from(["", "--features x,y"]),
)
def test_every_workspace_is_compiled_or_red(
    *, roots: list[Root] | None, tracked: bool, pins: int, features: str
) -> None:
    """The first red one's status, and every group of the others compiled."""
    trees = {f"r{index}/Cargo.toml": root for index, root in enumerate(roots or [])}
    own = features.split() or ["--all-features"]
    compiles = {name: iter(root.plan or []) for name, root in trees.items()}
    prepared = {"SDK": "sdk"}

    def answer(call: Call) -> Answer:
        if call.program == "git":
            return Answer(out=b"Cargo.toml\0" if tracked else b"")
        if call.program == "mise":
            assert call.argv == ["mise", "ls", "rust", "--json"]
            return Answer(pins, b"[]")
        name = call.after("--manifest-path")
        root = trees[name]
        if call.argv[1] == "fetch":
            return Answer(root.fetch)
        if call.argv[1] == "metadata":
            assert call.argv[-len(own) :] == own
            document = json.dumps(root.workspace.document()).encode()
            return root.account or Answer(out=document)
        check, red = next(compiles[name])
        flags = own
        if check.major is not None:
            flags = ["--no-default-features", "--features", f"pg{check.major}"]
        named = [word for spec in check.specs for word in ("-p", spec)]
        asked = ["cargo", "check", "--locked", "--manifest-path", name]
        assert call.argv == [*asked, *flags, *named]
        assert call.env["RUSTUP_TOOLCHAIN"] == check.toolchain
        assert ("RUSTFLAGS" in call.env) is check.harness
        assert call.env.get("MAJOR") == (check.major and str(check.major))
        return Answer(red)

    def resolved() -> list[str]:
        if roots is None:
            raise ExceptionGroup("no roots", [findings.RefusedError("no root")])
        return list(trees)

    def checks(inputs: msrv_plan.Inputs, _: object) -> msrv_plan.Plan:
        assert inputs.listing == b"[]"
        plan = trees[inputs.root].plan
        if plan is None:
            raise findings.RefusedError("no plan", subject=inputs.root)
        return msrv_plan.Plan(tuple(check for check, _ in plan))

    def register(majors: list[int]) -> tuple[int, dict[str, str]]:
        root = next(registering)
        want = {p.majors[-1] for p in root.workspace.members if p.majors}
        assert majors == sorted(want)
        return root.register, prepared

    registering = iter([
        root
        for root in trees.values()
        if not root.fetch
        and not root.account
        and any(check.major for check, _ in root.plan or [])
    ])
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(rust_workspaces, "resolved", resolved)
        patched.setattr(msrv_plan, "checks", checks)
        patched.setattr(rust_task, "register", register)
        patched.setattr(pgrx_env, "major_env", lambda major, _: {"MAJOR": major})
        with answering(answer, CLIPPY_FEATURES=features) as tools:
            said = ended(msrv_lint.TASK, lambda: msrv_lint.main([]))
    cargo = [call.argv[1] for call in tools.calls if call.program == "cargo"]
    if not tracked:
        assert (said.status, tools.programs()) == (0, ["git"])
        return
    if pins or roots is None:
        assert said.status != 0
        assert cargo == []
        assert ("no root" in said.err) is (roots is None)
        assert ("mise ls rust --json exited" in said.err) is bool(pins)
        return
    assert said.status == next((r.status for r in roots if r.status), 0)
    assert cargo.count("fetch") == len(roots)
    groups = [check for root in roots for check in root.compiled]
    assert cargo.count("check") == len(groups)
    if said.status == 0:
        counted = (
            f"{len(groups)} declared minimum(s) compiled" if groups else "no member"
        )
        assert f"{msrv_lint.TASK}: {counted}" in said.out
