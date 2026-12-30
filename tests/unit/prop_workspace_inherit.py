"""workspace_inherit.py's verdict, on workspaces nobody wrote down.

The properties of `test_workspace_inherit.py`'s fixed rows (#1548),
over generated `[workspace.package]` tables and cargo's per-member
account of them:

- Invariance (V): a declared key is a finding exactly when no member
  reports what the declaration resolves to for it (the value itself,
  or for a path key the same file rebased from the member's
  directory, or for a readme declared true any readme at all); the
  order of the members never changes the findings, and a key cargo
  cannot judge, a readme declared false among them, is reported
  unjudged, never a finding.
- Invariance (V): the members read are the packages cargo's account
  names as members, in its order.
- Invariance (V): the command judges every root, past a red one: a root
  is one finding, one line that says every key is inherited, or a skip
  where it declares none (#3666). cargo answers in this process
  (tests/support/answering.py).
- Refusal (R): whatever cargo's account and the root manifest hold, a
  root is judged or refused by name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, rust_workspaces
from belt import workspace_inherit as wi
from tests.support import git_lists, prop_toml
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_cargo_metadata import WORKSPACES, Workspace
from tests.support.prop_damaged import broken

ROOT = Path("/ws")
VALUE_KEYS = sorted(set(wi.REPORTED) - set(wi.PATH_KEYS))
VALUE = st.one_of(st.text(max_size=6), st.lists(st.text(max_size=4), max_size=2))
# What a path key can declare: a file, and for a readme whether there is one.
FILE = st.sampled_from(["README.md", "docs/README.md", "../LICENSE"])
DECLARED: dict[str, st.SearchStrategy[object]] = {
    "license-file": FILE,
    "readme": FILE | st.booleans(),
}
DIR = st.lists(st.from_regex(r"[a-z]{1,5}", fullmatch=True), max_size=2).map("/".join)


@dataclass(frozen=True)
class Drawn:
    """A declaration, and the members as cargo reports them."""

    table: dict[str, object]
    members: list[dict[str, object]]
    # The declared keys some member reports what the declaration gives it.
    taken: set[str]

    @property
    def undecided(self) -> set[str]:
        """Name the keys cargo's account cannot decide: a readme declared false."""
        return {"readme"} if self.table.get("readme") is False else set()

    @property
    def inert(self) -> set[str]:
        """Name the keys that reach no member."""
        return set(self.table) - self.taken - self.undecided


def inherited(key: str, declared: object, directory: Path) -> object:
    """Give what cargo reports for a member that takes a key.

    Returns:
        The value; a file by its path from the member, a readme declared
        true by the one cargo finds, and declared false by none.

    """
    if key not in wi.PATH_KEYS:
        return declared
    if isinstance(declared, str):
        return os.path.relpath(ROOT / declared, directory)
    return "README.md" if declared is True else None


def draw_workspace(draw: st.DrawFn) -> Drawn:
    """Draw a declaration, members, and which keys some member takes.

    Returns:
        The three.

    """
    keys = draw(
        st.lists(st.sampled_from([*VALUE_KEYS, *wi.PATH_KEYS]), unique=True, max_size=5)
    )
    table = {key: draw(DECLARED.get(key, VALUE)) for key in keys}
    members: list[dict[str, object]] = []
    taken: set[str] = set()
    for index in range(draw(st.integers(1, 4))):
        directory = ROOT / draw(DIR) / f"m{index}"
        package: dict[str, object] = {
            "name": f"m{index}",
            "manifest_path": str(directory / "Cargo.toml"),
        }
        for key, declared in table.items():
            takes = draw(st.booleans())
            own: st.SearchStrategy[object] = st.sampled_from([None, [], "own"])
            if key == "readme" and declared is True:
                own = st.none()
            reported = inherited(key, declared, directory) if takes else draw(own)
            package[wi.REPORTED[key]] = reported
            if takes or reported == declared:
                taken.add(key)
        members.append(package)
    if table.get("readme") is False:
        taken.discard("readme")
    return Drawn(table, members, taken)


workspace = st.composite(draw_workspace)


def typed(members: list[dict[str, object]]) -> list[wi.Member]:
    """Decode drawn packages the way the check decodes cargo metadata.

    Returns:
        The members.

    """
    return [wi.read_member(m, decoded.as_str(m["name"], "name")) for m in members]


# A key nobody takes, and only that, is a finding.
@given(workspace())
def test_a_finding_exactly_when_nobody_takes_it(drawn: Drawn) -> None:
    """Findings are the declared keys no member reports."""
    report: list[str] = []
    found = wi.judge(drawn.table, typed(drawn.members), ROOT, report)
    assert {f.key for f in found} == drawn.inert
    assert {line.partition(":")[0] for line in report} == drawn.undecided


@given(st.data(), workspace())
def test_member_order_does_not_matter(data: st.DataObject, drawn: Drawn) -> None:
    """The same members in any order, the same keys found."""
    shuffled = data.draw(st.permutations(drawn.members))
    one = [f.key for f in wi.judge(drawn.table, typed(drawn.members), ROOT, [])]
    two = [f.key for f in wi.judge(drawn.table, typed(shuffled), ROOT, [])]
    assert one == two


@given(st.sampled_from([*sorted(wi.UNRESOLVABLE), "resolver"]), workspace())
def test_unjudgeable_keys_are_reported(key: str, drawn: Drawn) -> None:
    """Named in the report, never a finding."""
    report: list[str] = []
    found = wi.judge({**drawn.table, key: False}, typed(drawn.members), ROOT, report)
    assert key not in {f.key for f in found}
    why = wi.UNRESOLVABLE.get(key, "not a key cargo reports per package")
    assert f"{key}: {why}" in report


@given(WORKSPACES)
def test_the_members_are_the_ones_cargo_names(drawn: Workspace) -> None:
    """Never another party's package, in cargo's order."""
    root, members = wi.metadata(drawn.document())
    assert str(root) == drawn.document()["workspace_root"]
    want = [(p.name, f"{p.manifest_directory}/Cargo.toml") for p in drawn.members]
    assert [(m.name, str(m.manifest_path)) for m in members] == want


@dataclass(frozen=True)
class Root:
    """One workspace of a tree: its declaration, and how cargo ends."""

    drawn: Drawn
    # Whether cargo's account names the members as the workspace's.
    named: bool
    fetch: Answer
    # What cargo answers in place of its account, where it gives none.
    unread: Answer | None

    def document(self) -> dict[str, object]:
        """Write cargo's account, its manifest under ROOT.

        Returns:
            The document, a package of another party beside the members.

        """
        packages = [{**m, "id": m["name"]} for m in self.drawn.members]
        other = {"id": "other", "name": 1, "manifest_path": None}
        return {
            "workspace_root": str(ROOT),
            "workspace_members": [p["id"] for p in packages] if self.named else [],
            "packages": [*packages, other],
        }

    @property
    def red(self) -> bool:
        """Say whether the root is refused."""
        if self.fetch.status or self.unread:
            return True
        return bool(self.drawn.table) and (not self.named or bool(self.drawn.inert))


ROOTS = st.builds(
    Root,
    drawn=workspace(),
    named=st.sampled_from([True, True, True, False]),
    fetch=st.builds(Answer, st.sampled_from([0, 0, 0, 101]), err=st.binary(max_size=8)),
    unread=st.sampled_from([
        *[None] * 6,
        Answer(101),
        Answer(0, b"{"),
        Answer(0, b"\xff"),
        Answer(0, b"[]"),
    ]),
)


@given(roots=st.lists(ROOTS, max_size=3), tracked=st.booleans())
def test_every_root_is_judged(*, roots: list[Root], tracked: bool) -> None:
    """One finding for each red one, one line for each that holds."""
    trees = {f"r{index}/Cargo.toml": root for index, root in enumerate(roots)}

    def answer(call: Call) -> Answer:
        if call.program == "git":
            return git_lists.listed(call, ["Cargo.toml"] if tracked else [])
        root = trees[call.after("--manifest-path")]
        if call.argv[1] == "fetch":
            return root.fetch
        return root.unread or Answer(out=json.dumps(root.document()).encode())

    tables = iter([r for r in roots if not r.fetch.status and not r.unread])
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(rust_workspaces, "resolved", lambda: list(trees))
        patched.setattr(wi, "workspace_package", lambda _: next(tables).drawn.table)
        with answering(answer, MISE_TASK_NAME=wi.TASK) as tools:
            assert wi.main([]) == 0
    if not tracked:
        assert "no Cargo.toml tracked" in tools.out
        return
    refused = [
        line
        for line in tools.err.split("\n")
        if line.startswith(f"{wi.TASK}: ") and ": unjudged — " not in line
    ]
    red = [name for name, root in trees.items() if root.red]
    assert len(refused) == len(red)
    assert all(
        line.startswith(f"{wi.TASK}: {name}: ")
        for name, line in zip(red, refused, strict=True)
    )
    held = [name for name, root in trees.items() if root.drawn.table and not root.red]
    assert [
        n for n in trees if f"{n}: {len(trees[n].drawn.table)} [" in tools.out
    ] == held


@given(
    WORKSPACES.map(Workspace.document).flatmap(broken),
    st.one_of(
        st.none(),
        st.binary(max_size=20),
        prop_toml.document("workspace").map(prop_toml.written).map(str.encode),
        st.fixed_dictionaries({"package": prop_toml.document(*wi.REPORTED)}).map(
            lambda table: prop_toml.written({"workspace": table}).encode()
        ),
    ),
)
def test_any_account_and_manifest_are_judged_or_refused(
    document: object, manifest: bytes | None
) -> None:
    """By name, whatever either holds; the manifest is read where cargo says."""
    with tempfile.TemporaryDirectory() as scratch:
        if decoded.is_object(document) and document.get("workspace_root") == "/ws":
            document = {**document, "workspace_root": scratch}
        if manifest is not None:
            Path(scratch, "Cargo.toml").write_bytes(manifest)
        account = document
        with answering(lambda _: Answer()) as tools:
            judged = outcome(lambda: wi.check(account, "Cargo.toml"))
    if judged is None:
        assert "Cargo.toml" in tools.out
    else:
        assert judged.subject.endswith("Cargo.toml")
