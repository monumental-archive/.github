"""rust_build.py, the Rust release compile, on any workspace and tools (#3652).

The properties of `test_rust_build.py`'s fixed rows, over generated
workspaces, inputs, tool statuses and cargo's messages. The tools are
replaced in process, as `subprocess.run` starts them, the build writing
each program it reports; `notices.fill`, whose properties are
prop_notices.py's, keeps what it is handed.

- V: the stage holds each program of the packages released, once, from
  where cargo said it is, mode 0755, and nothing else; the licence texts
  are filled for exactly the packages that ship one; and the plan names
  each. A program cargo did not report, two that are one file, and none at
  all are each refused.
- V: a tool that fails ends it with that tool's status, and nothing after
  it runs.
- R: metadata, and messages, of any other shape are refused by name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import cargo_workspace, decoded, pinned, tracked
from belt.release import notices, rust_build
from tests.support.ended import ended
from tests.support.endings import ending
from tests.support.prop_cargo_metadata import WORKSPACES, Package, Workspace
from tests.support.prop_json import JSON
from tests.support.prop_misshapen import misshapen
from tests.unit.release import texts

if TYPE_CHECKING:
    from collections.abc import Mapping

MUSL = "x86_64-unknown-linux-musl"
TARGET = st.sampled_from([
    MUSL,
    "x86_64-unknown-linux-gnu",
    "aarch64-apple-darwin",
    "x86_64-pc-windows-msvc",
])
LINKED = {
    MUSL: " -C link-arg=-Wl,-S",
    "x86_64-unknown-linux-gnu": "",
    "aarch64-apple-darwin": " -C link-arg=-Wl,-S",
    "x86_64-pc-windows-msvc": " -C link-arg=/Brepro",
}
# The programs a release starts, in the order it does, by their first words.
TOOLS = ["rustup target", "sudo apt-get update", "sudo apt-get install", "auditable"]
WORD = st.from_regex(r"[a-z-]{1,6}", fullmatch=True)


def no_message(line: str) -> bool:
    """Say whether a line is a macro's own words, and none of cargo's.

    Returns:
        True for one line that opens no object.

    """
    return not line.startswith("{") and len(f"{line}|".splitlines()) == 1


class Asked(NamedTuple):
    """What a caller states; an input is None where the step sets none."""

    target: str
    package: str | None
    plan_class: str | None
    prefix: str | None
    suffix: str | None
    epoch: str | None
    plan_dir: str | None

    def environment(self) -> dict[str, str]:
        """Write the step's environment.

        Returns:
            Each input that is set.

        """
        named = {
            "TARGET": self.target,
            "STAGE_DIR": "stage",
            "PACKAGE": self.package,
            "PLAN_CLASS": self.plan_class,
            "PLAN_DOC_PREFIX": self.prefix,
            "PLAN_ARTIFACT_SUFFIX": self.suffix,
            "SOURCE_DATE_EPOCH": self.epoch,
            "PLAN_DIR": self.plan_dir,
            "GITHUB_WORKSPACE": "/work",
        }
        return {name: value for name, value in named.items() if value is not None}


class Tools(NamedTuple):
    """How the tools answer.

    `fails` is the one that does, and its status. `lost` are the programs
    cargo does not report, by their place among those released; `noise`
    what macros print.
    """

    fails: tuple[str, int] | None
    lost: set[int]
    noise: list[str]


class Build(NamedTuple):
    """What a run did."""

    status: int
    err: str
    ran: list[str]
    handed: Mapping[str, str]
    filled: list[notices.Shipment]
    stage: dict[str, tuple[bytes, int]]
    plan: object
    planned: list[str]


def optional(value: st.SearchStrategy[str]) -> st.SearchStrategy[str | None]:
    """Draw an input that is set, stated blank or not set.

    Returns:
        The strategy.

    """
    return value | value | value | st.sampled_from([None, ""])


def asks(workspace: Workspace) -> st.SearchStrategy[Asked]:
    """Draw a caller's inputs over a workspace.

    Returns:
        The strategy: a package it names is one there or one that is not.

    """
    names = [package.name for package in workspace.packages]
    return st.builds(
        Asked,
        target=TARGET,
        package=st.sampled_from([None, None, None, "", "Absent", *names]),
        plan_class=optional(st.sampled_from(["rust-binary", "oci-image"])),
        prefix=optional(WORD),
        suffix=optional(WORD),
        epoch=optional(st.just("1700000000")),
        plan_dir=optional(st.just("out/plans")),
    )


TOOLED = st.builds(
    Tools,
    fails=st.none()
    | st.none()
    | st.tuples(st.sampled_from(TOOLS), st.integers(1, 255)),
    lost=st.just(set[int]()) | st.sets(st.integers(0, 3), max_size=1),
    noise=st.lists(st.text(max_size=8).filter(no_message), max_size=2),
)


def releases(workspace: Workspace, asked: Asked) -> list[Package]:
    """Say which packages a release builds.

    Returns:
        The one named, else each default member that is no pgrx extension
        and no fuzz harness, which cargo leaves out by name.

    """
    if asked.package:
        return [p for p in workspace.packages if p.name == asked.package]
    left = {p.name for p in workspace.members if p.majors or p.harness}
    return [p for p in workspace.defaults if p.name not in left]


def bins(package: Package) -> list[str]:
    """Name a package's programs.

    Returns:
        Each, in cargo's order.

    """
    return [name for name, kinds in package.targets if "bin" in kinds]


def message(package_id: str, name: str, executable: str | None) -> str:
    """Spell cargo's message of one target it built.

    Returns:
        The line.

    """
    return json.dumps({
        "reason": "compiler-artifact",
        "package_id": package_id,
        "target": {"name": name},
        "executable": executable,
    })


def built(workspace: Workspace, asked: Asked, tools: Tools) -> Build:
    """Run the command over a workspace.

    Returns:
        What it did.

    """
    ran: list[str] = []
    handed: dict[str, str] = {}
    filled: list[notices.Shipment] = []
    release = Path("target", asked.target, "release")
    ending_ = ".exe" if "windows" in asked.target else ""

    def run(
        argv: list[str],
        *,
        check: bool,
        env: Mapping[str, str] | None = None,
        **_: object,
    ) -> subprocess.CompletedProcess[bytes]:
        assert check
        ran.append(" ".join(argv))
        if tools.fails and tools.fails[0] in ran[-1]:
            raise subprocess.CalledProcessError(tools.fails[1], argv)
        handed.update(env or {})
        lines = [*tools.noise, message("a library", "tool", None)]
        shipping = [(p, b) for p in releases(workspace, asked) for b in bins(p)]
        for index, (package, name) in enumerate(shipping):
            file = release / f"{name}{ending_}"
            texts_of = f"{package.name} {name}"
            if index not in tools.lost:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(texts_of)
                file.chmod(0o600)
                lines.append(message(package.id, name, str(file)))
        out = "".join(f"{line}\n" for line in lines)
        return subprocess.CompletedProcess(argv, 0, out.encode())

    def fill(_half: object, shipment: notices.Shipment, stage: Path) -> None:
        assert stage == Path("stage")
        filled.append(shipment)

    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(subprocess, "run", run)
        patched.setattr(pinned, "toolchain", str)
        patched.setattr(cargo_workspace, "workspace", workspace.document)
        patched.setattr(tracked, "answer", lambda *_: b"1600000000\n")
        patched.setattr(notices, "fill", fill)
        for name, value in asked.environment().items():
            patched.setenv(name, value)
        patched.chdir(scratch)
        did = ended("rust-build", lambda: rust_build.main([]))
        plan = Path(asked.plan_dir or "plan", "plan.json")
        return Build(
            did.status,
            did.err,
            ran,
            handed,
            filled,
            texts.held(Path("stage")),
            decoded.json_file(plan) if plan.exists() else None,
            [line for line in did.out.splitlines() if "plans inventory" in line],
        )


A = Package(
    name="a",
    version="1.0.0",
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
    targets=(("tool", ("bin",)),),
)


def standing(*packages: Package) -> Workspace:
    """Make a workspace of these default members, for a row always run.

    Returns:
        The workspace.

    """
    return Workspace(packages, {package.id: () for package in packages}, packages)


def entries(asked: Asked, names: list[str]) -> list[object]:
    """Write the plan of these packages.

    Returns:
        Its entries.

    """
    return [
        {
            "class": asked.plan_class,
            "doc": f"{asked.prefix}{name}",
            "params": {"cargoPackage": name},
        }
        | ({"artifact": f"{name}{asked.suffix}"} if asked.suffix else {})
        for name in names
    ]


# A caller that states a plan's every input, and tools that all answer.
PLANNED = Asked(MUSL, None, "rust-binary", "sbom-cargo-", "-cli", None, None)
FINE = Tools(None, set(), [])


def verdict(shipping: list[tuple[Package, str]], lost: set[int]) -> str | None:
    """Say why a build's programs are not a release.

    Returns:
        The refusal's words; None where they are one.

    """
    if not shipping:
        return "no bin targets in scope — nothing to ship"
    seen = set()
    for index, (_, name) in enumerate(shipping):
        if index in lost:
            return f"expected binary {name} was not produced"
        if name in seen:
            return f"two packages both build a binary named {name}"
        seen.add(name)
    return None


@given(WORKSPACES.flatmap(lambda drawn: st.tuples(st.just(drawn), asks(drawn))), TOOLED)
@example((standing(A), PLANNED), FINE)
@example((standing(A), PLANNED._replace(plan_class=None)), FINE)
@example((standing(A), PLANNED), Tools(None, {0}, []))  # one not reported
@example((standing(A), PLANNED._replace(suffix=None)), FINE)
@example(
    (standing(A, replace(A, name="b")), PLANNED), FINE
)  # one file for two programs
def test_a_release_ships_every_program_or_is_refused(
    released: tuple[Workspace, Asked], tools: Tools
) -> None:
    """V, both, against the workspace as drawn."""
    workspace, asked = released
    did = built(workspace, asked, tools)
    if asked.plan_class and not asked.prefix:
        unset = "PLAN_DOC_PREFIX must be set (a plan names a document)"
        assert (did.status, did.err) == (1, f"::error::rust-build: {unset}\n")
        assert did.ran == []
        return
    covered = releases(workspace, asked)
    names = sorted(package.name for package in covered if bins(package))
    starts = [t for t in TOOLS if "sudo" not in t or asked.target == MUSL]
    if tools.fails and tools.fails[0] in starts:
        tool, status = tools.fails
        assert (did.status, did.err) == (status, "")
        assert len(did.ran) == starts.index(tool) + 1
        assert did.stage == {}
        assert did.plan is None
        return
    assert len(did.ran) == len(starts)
    scope = [asked.package] if asked.package else [p.name for p in covered]
    flags = "".join(f" --package {name}" for name in scope)
    assert did.ran[-1].endswith(f" --target {asked.target}{flags}")
    assert did.handed["RUSTFLAGS"] == (
        f"--remap-path-prefix=/work=/build{LINKED[asked.target]}"
    )
    assert did.handed["SOURCE_DATE_EPOCH"] == (asked.epoch or "1600000000")
    assert did.filled == [
        notices.Shipment([p.name for p in covered if bins(p)], asked.target)
    ]
    shipping = [(package, name) for package in covered for name in bins(package)]
    why = verdict(shipping, tools.lost)
    said = f"::error::rust-build: {why}\n" if why else ""
    assert (did.status, did.err) == (1 if why else 0, said)
    if why:
        assert did.plan is None
        return
    suffix = ".exe" if "windows" in asked.target else ""
    assert did.stage == {
        f"{name}{suffix}": (f"{package.name} {name}".encode(), 0o755)
        for package, name in shipping
    }
    if not asked.plan_class:
        assert did.plan is None
        return
    assert did.plan == entries(asked, names)
    assert did.planned == [
        f"::notice::plans inventory {asked.prefix}{name} for package {name}"
        for name in names
    ]


@given(misshapen(WORKSPACES.map(Workspace.document)), st.none() | st.just("a"))
def test_any_metadata_is_a_scope_or_refused(
    drawn: dict[str, object], package: str | None
) -> None:
    """R, by the field's name."""
    end = ending(lambda: rust_build.scope(drawn, package))
    if end.returned is None:
        assert len(end.said) == 1
        assert end.said[0].startswith("cargo metadata: ")
        assert " is not a" in end.said[0]


MESSAGE = st.fixed_dictionaries(
    {},
    optional={
        "executable": st.just("/t") | JSON,
        "package_id": st.just("a") | JSON,
        "target": st.fixed_dictionaries({"name": st.just("t") | JSON}) | JSON,
    },
)


@given(
    st.lists(MESSAGE.map(json.dumps), max_size=3).map(lambda m: "\n".join(m).encode())
    | st.binary()
    | st.binary().map(b"{".__add__)
)
@example(b'{"executable": 1}')
@example(b"{")
def test_any_messages_name_programs_or_are_refused(said: bytes) -> None:
    """R: a program is a path cargo named, by a package and a target."""
    end = ending(lambda: rust_build.programs(said))
    if end.returned is None:
        assert len(end.said) == 1
        assert end.said[0].startswith("cargo build: ")
    else:
        named = {}
        for line in said.splitlines():
            each = decoded.load_json(line) if line.startswith(b"{") else {}
            assert decoded.is_object(each)
            if each.get("executable") is not None:
                target = decoded.as_object(each["target"], "target")
                named[each["package_id"], target["name"]] = each["executable"]
        assert named == {key: str(path) for key, path in end.returned.items()}
