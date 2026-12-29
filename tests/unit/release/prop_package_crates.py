"""package_crates.py's Package step, on any workspace, bytes and cargo.

The properties of `test_package_crates.py`'s fixed rows (#1556), over
generated workspaces. `cargo` is replaced in-process, as `subprocess.run`
starts it: each run writes a crate for every member it is not told to
leave out, as cargo does whatever a member's `publish` says, but one drawn
as not written; the `--no-verify` run writes the verified ones again, each
maybe changed.

- V: any byte difference in a verified crate between the two runs (a
  flipped bit, a byte added, a byte lost, or the crate gone) is a finding
  naming that crate, and every crate whose bytes did not move goes
  unnamed; an extension's crate, never verified, is never compared, and
  without an extension there is no second run.
- V: what is left is exactly the crates of the members that publish to
  crates.io, and one of those cargo did not write is a finding.
- V: a cargo that fails ends the step with its status.
- R: metadata of any other shape is refused by the field, or read.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import hashlib
import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import cargo_workspace, pinned
from belt.release import crates_io_members
from belt.release import package_crates as crates
from tests.support.ended import ended
from tests.support.endings import ending
from tests.support.prop_cargo_metadata import WORKSPACES, Package, Workspace
from tests.support.prop_json import JSON
from tests.support.prop_misshapen import misshapen

VERIFIED = "cargo package --workspace --locked"


class Cargo(NamedTuple):
    """What each run of cargo writes and ends with.

    `first` and `second` are the crates by file name, and `fails` the run
    that fails and its status.
    """

    first: dict[str, bytes]
    second: dict[str, bytes]
    fails: tuple[int, int] | None


class Did(NamedTuple):
    """What the step did: its end, its output, cargo's runs and what is left."""

    status: int
    printed: str
    ran: list[str]
    left: dict[str, bytes]


@st.composite
def changed(draw: st.DrawFn, data: bytes) -> bytes:
    """Change some bytes: flip a bit, add a byte, or lose one.

    Returns:
        Bytes that differ from `data`.

    """
    how = draw(st.sampled_from(["flip", "add", "lose"] if data else ["add"]))
    if how == "add":
        at = draw(st.integers(0, len(data)))
        return data[:at] + bytes([draw(st.integers(0, 255))]) + data[at:]
    at = draw(st.integers(0, len(data) - 1))
    if how == "lose":
        return data[:at] + data[at + 1 :]
    bit = 1 << draw(st.integers(0, 7))
    return data[:at] + bytes([data[at] ^ bit]) + data[at + 1 :]


def crate(package: Package) -> str:
    """Name the file cargo writes for a member.

    Returns:
        The name.

    """
    return f"{package.name}-{package.version}.crate"


def excluded(names: list[str]) -> str:
    """Spell members left out as a run's flags.

    Returns:
        The flags, a space before each.

    """
    return "".join(f" --exclude {name}" for name in names)


@st.composite
def runs(draw: st.DrawFn) -> tuple[Workspace, Cargo]:
    """Draw a workspace, and what each run of cargo makes of it.

    Returns:
        It, and the cargo.

    """
    workspace = draw(WORKSPACES)
    # Cargo leaves out by name.
    extensions = {p.name for p in workspace.members if p.majors}
    harnesses = {p.name for p in workspace.members if p.harness}
    first: dict[str, bytes] = {}
    second: dict[str, bytes] = {}
    for package in workspace.members:
        if package.name in harnesses:
            continue
        data = draw(st.binary(max_size=8))
        does = draw(st.sampled_from(["keeps", "keeps", "keeps", "moves", "loses"]))
        if package.name not in extensions and does != "loses":
            first[crate(package)] = data
        if does == "moves":
            data = draw(changed(data))
        if does != "loses" or draw(st.booleans()):
            second[crate(package)] = data
        elif package.name not in extensions:
            first[crate(package)] = data
    fails = draw(
        st.none() | st.none() | st.tuples(st.integers(0, 1), st.integers(1, 255))
    )
    return workspace, Cargo(first, second, fails)


def stepped(described: dict[str, object], cargo: Cargo) -> Did:
    """Run the step, as the launcher ends it, on a workspace described so.

    Returns:
        What it did.

    """
    ran: list[str] = []

    def run(argv: list[str]) -> subprocess.CompletedProcess[bytes]:
        ran.append(" ".join(argv))
        if cargo.fails and cargo.fails[0] == len(ran) - 1:
            return subprocess.CompletedProcess(argv, cargo.fails[1])
        writes = cargo.second if "--no-verify" in argv else cargo.first
        crates.PACKAGE.mkdir(parents=True, exist_ok=True)
        for old in crates.PACKAGE.iterdir():
            old.unlink()
        for name, data in writes.items():
            (crates.PACKAGE / name).write_bytes(data)
        return subprocess.CompletedProcess(argv, 0)

    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(subprocess, "run", run)
        patched.setattr(pinned, "toolchain", str)
        patched.setattr(cargo_workspace, "workspace", lambda: described)
        patched.chdir(tmp)
        did = ended("package-crates", lambda: crates.main([]))
        left = {c.name: c.read_bytes() for c in Path(tmp).rglob("*.crate")}
    return Did(did.status, did.out + did.err, ran, left)


def digest(data: bytes) -> str:
    """Hash bytes as the step does.

    Returns:
        The sha256, hex.

    """
    return hashlib.sha256(data).hexdigest()


def moved(cargo: Cargo) -> list[str]:
    """Say which verified crates the second run did not reproduce.

    Returns:
        A line for each, in name order.

    """
    lines = []
    for name, data in sorted(cargo.first.items()):
        if name not in cargo.second:
            lines.append(
                f"{name} was not written when packaged again without verifying"
            )
        elif cargo.second[name] != data:
            lines.append(
                f"{name} changed when packaged again without verifying:"
                f" {digest(data)} verified, {digest(cargo.second[name])} now"
            )
    return lines


# An ordinary member, and a pgrx extension beside it.
A = Package(
    name="a",
    version="0.1.0",
    member=True,
    directory="a",
    rust_version=None,
    publish=None,
    features=(),
    default=None,
    pgrx=False,
    harness=False,
    license=None,
    license_file=None,
    targets=(),
)
B = replace(A, name="b", publish=(), features=("pg18",), pgrx=True)
BESIDE = Workspace((A, B), {A.id: (), B.id: ()}, ())


def found(lines: list[str]) -> str:
    """Spell findings as the step prints them.

    Returns:
        A line for each.

    """
    return "".join(f"::error::package-crates: {line}\n" for line in lines)


@given(st.data())
@example(None)
def test_what_is_left_is_what_crates_io_receives(data: st.DataObject | None) -> None:
    """V, all three, against the workspace and the bytes as drawn.

    The row that is always run is one verified crate whose one bit moved,
    beside an extension.
    """
    one_bit = Cargo(
        {"a-0.1.0.crate": b"\x00"},
        {"a-0.1.0.crate": b"\x01", "b-0.1.0.crate": b""},
        None,
    )
    workspace, cargo = data.draw(runs()) if data else (BESIDE, one_bit)
    did = stepped(workspace.document(), cargo)
    members = workspace.members
    left_out = [p.name for p in members if p.majors or p.harness]
    harnesses = [p.name for p in members if p.harness]
    want = [f"{VERIFIED}{excluded(left_out)}"]
    if left_out != harnesses and cargo.first:
        want.append(f"{VERIFIED} --no-verify{excluded(harnesses)}")
    if cargo.fails and cargo.fails[0] < len(want):
        run, status = cargo.fails
        said = f"package-crates: {want[run]} exited {status}\n"
        assert (did.status, did.printed) == (status, said)
        assert did.ran == want[: run + 1]
        return
    assert did.ran == want
    if left_out != harnesses and not cargo.first:
        said = found(["cargo package wrote no crate to verify"])
        assert (did.status, did.printed) == (1, said)
        return
    again = left_out != harnesses
    if again and moved(cargo):
        assert (did.status, did.printed) == (1, found(moved(cargo)))
        return
    written = cargo.second if again else cargo.first
    ships = {
        crate(p): p for p in members if p.publish is None or "crates-io" in p.publish
    }
    lost = [
        f"{p.name} {p.version} publishes to crates.io,"
        f" but cargo package wrote no {name}"
        for name, p in ships.items()
        if name not in written
    ]
    if lost:
        assert (did.status, did.printed) == (1, found(lost))
        return
    assert did.status == 0
    assert did.left == {name: written[name] for name in ships}
    assert did.printed == "".join(
        f"{name} is not published to crates.io (publish key); not a release subject\n"
        for name in sorted(set(written) - set(ships))
    )


@given(misshapen(WORKSPACES.map(Workspace.document)))
@example({"workspace_members": []})
def test_the_step_refuses_a_document_that_is_not_cargo_s(
    drawn: dict[str, object],
) -> None:
    """R: with the words of the reader the publisher shares, before any cut."""
    end = ending(lambda: crates_io_members.members(drawn))
    did = stepped(drawn, Cargo({"x-1.crate": b""}, {"x-1.crate": b""}, None))
    if end.said:
        assert (did.status, did.printed) == (1, found(end.said))
        assert did.left == {"x-1.crate": b""}
    else:
        assert did.status in {0, 1}


@given(misshapen(WORKSPACES.map(Workspace.document)) | JSON)
def test_any_metadata_names_members_or_is_refused(drawn: object) -> None:
    """R: never an empty set for a document that is not cargo's."""
    end = ending(lambda: crates_io_members.members(drawn))
    if end.returned is None:
        assert len(end.said) == 1
        assert " is not a" in end.said[0]
    else:
        assert isinstance(drawn, dict)
