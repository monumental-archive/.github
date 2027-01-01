"""break_check.py's verdict, on changes nobody wrote down (#3653).

Each example is a real history the gate would check out, so git answers for it;
cargo, cargo-semver-checks, stele and mise are stood in for, with drawn
answers:

- V: the check is red exactly when stele reads no declared break and a crate
  or a record of the base lost something, or a crate could not be measured;
  each loss is named once, and each crate and record that kept all is said.
- V: a record's lines end at LF, CR and CRLF alone, and its name is said
  on one line whatever it holds, a newline and a command of the runner's
  among it (#3700).
- R: a HEAD that is no merge, a cargo nobody pins, a stele that fails and a
  title the step does not state are refused; a tree with no crate and no
  record is skipped.
- R: `features` reads any metadata document into keys or refuses it.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import break_check, decoded, pinned, workflow_command
from tests.support import histories
from tests.support.answering import Answer, Call, answering
from tests.support.ended import Ended, ended
from tests.support.prop_cargo_metadata import WORKSPACES, Package, Workspace
from tests.support.prop_json import JSON

TASK = "break:check"
MANIFEST = "Cargo.toml"


# What cargo-semver-checks counts as a library's kind of target.
LIBRARY = {"lib", "rlib", "dylib", "cdylib", "staticlib"}


def library(crate: Package) -> bool:
    """Say whether a crate has a library target.

    Returns:
        True when any target is of a library's kind.

    """
    return any(LIBRARY & set(kinds) for _, kinds in crate.targets)


def features(crate: Package) -> list[str]:
    """List a crate's features, as its `[features]` keys are.

    Returns:
        The names, sorted.

    """
    return sorted({*crate.features, *([] if crate.default is None else ["default"])})


def workspace(packages: list[Package]) -> Workspace:
    """Put packages in a workspace, no edge between them.

    Two members never share a name, which cargo refuses; a member and another
    party's package may.

    Returns:
        The workspace, of the first member of each name.

    """
    members = {
        package.name: package for package in reversed(packages) if package.member
    }
    held = tuple(p for p in packages if not p.member or members[p.name] is p)
    return Workspace(held, {package.id: () for package in held}, ())


# One whose rest would stand as a command of its own.
PLANTED = "a\n::error::x.snapshot.txt"
# A record's name: bytes git quotes, and ones no UTF-8 text holds.
WRITTEN = (
    PLANTED,
    "api.snapshot.txt",
    "sub/a b.snapshot.sql",
    "::x.snapshot.txt",
    "é.snapshot.s",
)
NOT_UTF_8 = "\udce9t\udce9.snapshot.txt"
PROMISE = st.sampled_from(["fn a()", "fn b()", "fn c\f()", "é\u2028", ""])
BREAK = st.sampled_from(["\n", "\r\n", "\r"])
CONTENT = st.lists(st.tuples(PROMISE, BREAK), max_size=4).map(
    lambda lines: "".join(text + end for text, end in lines)
)


def records(*names: str) -> st.SearchStrategy[dict[str, str]]:
    """Draw a tree's records under these names.

    Returns:
        The strategy.

    """
    return st.dictionaries(st.sampled_from(names), CONTENT, max_size=2)


class Side(NamedTuple):
    """The base's tree, or the head's: its crates, None for no Cargo.toml."""

    crates: Workspace | None
    records: dict[str, str]

    @property
    def files(self) -> dict[str, str]:
        """List the tree's files."""
        manifest = {} if self.crates is None else {MANIFEST: "[workspace]\n"}
        return {"README.md": "x\n"} | manifest | self.records

    @property
    def members(self) -> dict[str, Package]:
        """List the workspace's own crates, by name."""
        crates = self.crates.members if self.crates is not None else []
        return {crate.name: crate for crate in crates}

    @property
    def judged(self) -> set[str]:
        """Name the crates whose API is judged: published, with a library."""
        return {
            name
            for name, crate in self.members.items()
            if crate.publish != () and library(crate)
        }


def of_crates(drawn: Change) -> tuple[list[str], list[str]]:
    """Say what the crates of a change owe, by the definition.

    Returns:
        Each line said, and each loss or crate not measured.

    """
    base, head = drawn.base, drawn.head
    said: list[str] = []
    lost = [f"{name}: judged in the base" for name in base.judged - head.judged]
    for name, crate in head.members.items():
        if crate.publish == ():
            said.append(f"{name}: publish = false, not judged")
        elif not library(crate):
            said.append(f"{name}: no library target, not judged")
        elif name not in base.judged:
            said.append(f"{name}: new, nothing to break")
        elif crate.majors:
            kept = features(crate)
            gone = [f for f in features(base.members[name]) if f not in kept]
            lost += [f"{name}: feature {feature} removed" for feature in gone]
            said += [] if gone else [f"{name}: every feature of the base kept"]
        else:
            said.append(f"measuring {name} against HEAD^1")
            match drawn.statuses.get(name, 0):
                case 0:
                    said.append(f"{name}: no break")
                case 100:
                    lost.append(f"{name}: cargo-semver-checks measured a break")
                case status:
                    why = f"(cargo-semver-checks exited {status})"
                    lost.append(f"{name}: could not be measured {why}")
    return said, lost


def of_records(
    base: dict[str, str], head: dict[str, str]
) -> tuple[list[str], list[str]]:
    """Say what the records of a change owe, by the definition.

    Returns:
        Each line said, and each loss.

    """
    said: list[str] = []
    lost: list[str] = []
    for name in base | head:
        if base.get(name) == head.get(name):
            continue
        if name not in base:
            said.append(f"{name}: new, nothing to break")
        elif name not in head:
            lost.append(f"{name}: tracked in the base and not in the head")
        else:
            kept = re.split(r"\r\n|\r|\n", head[name])
            lines = re.split(r"\r\n|\r|\n", base[name])
            gone = [line for line in lines if line and line not in kept]
            lost += [f"{name}: lost {line}" for line in gone]
            said += [] if gone else [f"{name}: every line of the base kept"]
    return said, lost


class Change(NamedTuple):
    """A pull request as the gate checks it out, and what each tool answers."""

    base: Side
    head: Side
    statuses: dict[str, int]
    stele: str = "silent"
    shape: str = "merge"
    title: str | None = "feat: x"
    cargo: str = "pinned"

    def answer(self, call: Call) -> Answer | None:
        """Answer for every program but git, each by what was drawn.

        Returns:
            How it ends; None for a program the check does not start.

        """
        match call.program:
            case "cargo":
                # The base is asked of in a directory of its own.
                side = self.head if call.cwd is None else self.base
                assert side.crates is not None
                return Answer(out=json.dumps(side.crates.document()).encode())
            case "cargo-semver-checks":
                return Answer(self.statuses.get(call.after("-p"), 0))
            case "mise":
                return Answer(1)
            case "stele":
                # The message is the title's bytes, and no body.
                held = Path(call.after("--message-file")).read_bytes()
                assert held == f"{self.title}\n\n".encode(errors="surrogateescape")
                breaking = b"true" if self.stele == "breaking" else b"false"
                status = 2 if self.stele == "failed" else 0
                return Answer(status, b"type=feat\nbreaking=%s\n" % breaking)
            case _:
                return None


# The parents of the HEAD the gate checked out, by its shape.
PARENTS: dict[str, tuple[int, ...]] = {"merge": (0, 1), "plain": (0,), "root": ()}
# What a change makes of a crate the base has.
FATE = st.sampled_from(["kept", "kept", "removed", "features", "publish", "targets"])


def altered(crate: Package, fate: str) -> list[Package]:
    """Put a crate of the base through a change.

    Returns:
        The head's crate; none where it is removed.

    """
    match fate:
        case "removed":
            return []
        case "features":
            return [replace(crate, features=crate.features[1:], default=None)]
        case "publish":
            return [replace(crate, publish=())]
        case "targets":
            return [replace(crate, targets=())]
        case _:
            return [crate]


def draw_sides(draw: st.DrawFn) -> tuple[Side, Side, dict[str, int]]:
    """Draw a base, a head that changed it, and what measuring each crate says.

    Returns:
        The two, and a status for each crate the head has.

    """
    before = list(draw(WORKSPACES).packages)
    after = [held for crate in before for held in altered(crate, draw(FATE))]
    after += draw(WORKSPACES).packages
    in_base = draw(st.sampled_from([workspace(before)] * 3 + [None]))
    in_head = draw(st.sampled_from([workspace(after)] * 3 + [None]))
    # The base's tree is unpacked where the head has crates, and a Mac's disk
    # holds no name that is not UTF-8.
    held = records(*WRITTEN) if in_head else records(*WRITTEN, NOT_UTF_8)
    base, head = Side(in_base, draw(held)), Side(in_head, draw(held))
    status = st.sampled_from([0, 0, 100, 1, -9])
    return base, head, {name: draw(status) for name in head.members}


CHANGE = st.builds(
    lambda sides, *answers: Change(*sides, *answers),
    st.composite(draw_sides)(),
    st.sampled_from(["silent", "silent", "silent", "breaking", "failed"]),
    st.sampled_from(["merge", "merge", "merge", "plain", "root"]),
    st.sampled_from(["feat: x", "feat: x", "\udce9t\udce9", "", None]),
    st.sampled_from(["pinned", "pinned", "pinned", "unpinned"]),
)


def unmeasured(drawn: Change) -> tuple[int, str, list[str]] | None:
    """Say how the check ends before it measures anything, by the definition.

    Returns:
        Its status, its output, and what its refusals say; None where the
        change is measured.

    """
    rust = drawn.head.crates is not None
    records = drawn.head.records or drawn.base.records
    parents = len(PARENTS[drawn.shape])
    if not rust and drawn.shape == "root":
        return 1, "", ["git could not list the head's and the base's records"]
    if not rust and not records:
        why = "no Cargo.toml or compatibility record tracked"
        return 0, f"{TASK}: {why}, skipped\n", []
    if drawn.title is None:
        return 1, "", ["PR_TITLE must be set"]
    if drawn.stele == "failed":
        return 2, "", ["stele derive commit exited 2"]
    if drawn.stele == "breaking":
        return 0, f"{TASK}: declared breaking, nothing to hold\n", []
    refused = [f"HEAD has {parents} parent(s), not 2"] if parents != 2 else []
    if rust and drawn.cargo == "unpinned":
        refused.append("mise names no cargo that this repository pins")
    return (1, "", refused) if refused else None


def checked(drawn: Change) -> Ended:
    """Run the check where the gate would, on the change's history.

    Returns:
        How it ended.

    """
    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        *_, checked_out = history.commit(
            histories.Commit(files=drawn.base.files),
            histories.Commit(files=drawn.head.files, parents=(0,)),
            histories.Commit(files=drawn.head.files, parents=PARENTS[drawn.shape]),
        )
        history.refs({"HEAD": checked_out})
        history.track(checked_out)
        environ = {} if drawn.title is None else {"PR_TITLE": drawn.title}
        with (
            histories.standing(history.root, environ),
            answering(drawn.answer, real=["git"]),
            pytest.MonkeyPatch.context() as patched,
        ):
            if drawn.cargo == "unpinned":
                patched.setattr(pinned, "toolchain", pinned.named)
            return ended(TASK, lambda: break_check.main([]))


CORE = Package(
    name="core",
    version="1.0.0",
    member=True,
    directory="core",
    rust_version=None,
    publish=None,
    features=("pg17", "pg18"),
    default=None,
    pgrx=False,
    harness=False,
    license=None,
    license_file=None,
    targets=(("core", ("lib",)),),
)
KEPT = Side(workspace([CORE]), {})
EXT = replace(CORE, pgrx=True)
NAMES = (NOT_UTF_8, PLANTED, "::x.snapshot.txt")


@given(CHANGE)
@example(Change(KEPT, KEPT, {}))
@example(Change(KEPT, KEPT, {"core": 100}))
@example(Change(KEPT, KEPT, {"core": 1}))
@example(
    Change(
        Side(workspace([EXT]), {}),
        Side(workspace([replace(EXT, features=("pg18",))]), {}),
        {},
    )
)
@example(
    Change(
        Side(None, dict.fromkeys(NAMES, "a\n")),
        Side(None, dict.fromkeys(NAMES, "a\nb")),
        {},
    )
)
@example(Change(Side(None, {PLANTED: "", NOT_UTF_8: ""}), Side(None, {}), {}))
def test_an_undeclared_loss_is_red(drawn: Change) -> None:
    """Each loss named once, each thing kept said, and nothing else."""
    got = checked(drawn)
    early = unmeasured(drawn)
    if early is not None:
        status, out, refused = early
        assert (got.status, got.out, bool(got.err)) == (status, out, bool(refused))
        assert all(sentence in got.err for sentence in refused)
        return
    said, lost = of_records(drawn.base.records, drawn.head.records)
    if drawn.head.crates is not None:
        kept, gone = of_crates(drawn)
        said, lost = [*kept, *said], [*gone, *lost]
    if not said and not lost:
        said = ["no crate or changed record to hold"]
    # Each thing said begins with the task's name, whatever lines it holds.
    _, *told = got.out.split(f"{TASK}: ")
    assert sorted(told) == sorted(
        f"{workflow_command.encodable(line)}\n" for line in said
    )
    assert got.status == (1 if lost else 0)
    _, *found = got.err.split(f"{TASK}: ")
    named = [finding for finding in found if not finding.startswith("red — ")]
    wanted = sorted(map(workflow_command.encodable, lost))
    for finding, want in zip(sorted(named), wanted, strict=True):
        assert finding.startswith(want)


# A metadata document's fields, each of its own shape or of another.
IDS: st.SearchStrategy[object] = st.one_of(st.sampled_from(["a", "b"]), JSON)
PACKAGE: st.SearchStrategy[object] = st.one_of(
    st.fixed_dictionaries(
        {},
        optional={
            "name": st.one_of(st.just("core"), JSON),
            "id": IDS,
            "features": st.one_of(
                st.dictionaries(st.text(max_size=3), st.none(), max_size=3), JSON
            ),
        },
    ),
    JSON,
)
DOCUMENT: st.SearchStrategy[object] = st.one_of(
    st.fixed_dictionaries(
        {},
        optional={
            "packages": st.one_of(st.lists(PACKAGE, max_size=3), JSON),
            "workspace_members": st.one_of(st.lists(IDS, max_size=3), JSON),
        },
    ),
    JSON,
)
UNHASHED: object = {"packages": [{"name": "core", "id": []}], "workspace_members": [[]]}


@given(DOCUMENT)
@example(UNHASHED)
def test_any_document_is_read_or_refused(document: object) -> None:
    """A member's keys, sorted; or the reader's refusal."""
    try:
        keys = break_check.features(document, "core")
    except decoded.UndecodableError:
        return
    raw = decoded.as_object(document, "the document")
    members = decoded.as_array(raw.get("workspace_members", []), "the members")
    packages = [
        decoded.as_object(package, "a package")
        for package in decoded.as_array(raw["packages"], "the packages")
    ]
    assert keys == [
        key
        for package in packages
        if package.get("name") == "core" and package.get("id") in members
        for key in sorted(decoded.as_object(package.get("features", {}), "features"))
    ]
