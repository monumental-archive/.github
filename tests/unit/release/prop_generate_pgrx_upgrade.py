"""generate_pgrx_upgrade.py's run, on any repository, forge and container (#3656).

The properties of `test_generate_pgrx_upgrade.py`'s fixed rows. The
command runs whole in this process over a drawn tree: its extensions,
their upgrade graphs and data fragments, the build's pins, the release
listing (tests/support/prop_pgrx_releases.py), and at most one thing
that goes wrong for each extension. git is the planted repository's own
(tests/support/trees.py); `gh` and `docker` are answered here
(tests/support/answering.py).

- V: the run ends with the status of the step that failed, or a refusal
  that names what is missing, or 0; and it goes no further.
- V: where it ends 0, `files` names the record, each script placed and
  each fragment consumed, and nothing else; without a GITHUB_OUTPUT it
  names them nowhere.
- V: each extension is derived in the newest cell its previous release
  shipped and the mapping carries.
- V: a script is placed exactly for an extension whose previous release
  is installable and whose upgrade was proven, and holds the change and
  the author's fragment.
- V: the record names what the forge carries, as `lint:pg-upgrade-path`
  reads it.
- V: the build images are the mapping's rows, newest major first; any
  other `[build]` is refused in the belt's own words.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import itertools
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, pg_upgrade_path
from belt.release.pgrx import generate_pgrx_upgrade as generate
from tests.support import archives, trees
from tests.support import prop_pgrx_releases as releases
from tests.support import prop_toml as toml
from tests.support.answering import Answer, Call, Tools, answering
from tests.support.ended import ended
from tests.support.workflow_command import read_back

if TYPE_CHECKING:
    from collections.abc import Callable

# The majors a drawn release ships that the base-image mapping carries.
MAPPED = [pg for pg in releases.MAJORS if pg != "9"]
PREVIOUS = 'CREATE  FUNCTION "old"() RETURNS INT\nLANGUAGE c;\n'
ADDED = 'CREATE  FUNCTION "added"() RETURNS INT\nLANGUAGE c;\n'
SEED = "INSERT INTO seed VALUES (1);\n"
FRAGMENT = "UPDATE seed SET a = 2;"
PINS = '[tools]\nrust = "1.97.1"\n"cargo:cargo-pgrx" = "0.19.2"\n'

# What goes wrong, and the words of the refusal it ends in.
REFUSED = {
    "cut archive": "Compressed file ended",
    "no library": "has no usr/lib/postgresql/",
    "no schema": "carries no generated schema",
    "nothing built": "candidate build produced no generated schema",
    "underivable": "statement new since",
}
# The same for a step that fails, by its status.
FAILED = {"download": 1, "build": 101, "proof": 3, "chown": 126}


@dataclass(frozen=True)
class Extension:
    """One extension of the repository, and what goes wrong with it."""

    name: str
    edges: list[tuple[str, str]]
    fragment: str
    top: str
    wrong: str

    @property
    def crate(self) -> str:
        """The directory of its crate."""
        return f"crates/{self.name}"

    def candidate(self) -> str:
        """Write the schema its build generates.

        Returns:
            The previous one, a function added, and what cannot be derived.

        """
        return PREVIOUS + ADDED + (SEED if self.wrong == "underivable" else "")

    def outcome(self) -> str | int:
        """Say how its derivation ends.

        Returns:
            The words of a refusal, or a status.

        """
        if self.wrong == "underivable" and self.fragment:
            return 0
        return REFUSED.get(self.wrong) or FAILED.get(self.wrong, 0)

    def archive(self) -> bytes:
        """Pack its previous release, for any version and major.

        Returns:
            The tarball, with what is wrong with it.

        """
        files: dict[str, bytes] = {"LICENSES/MIT.txt": b"ours"}
        for pg in releases.MAJORS:
            if self.wrong != "no library":
                lib = f"{self.top}usr/lib/postgresql/{pg}/lib/{self.name}.so"
                files[lib] = b"elf"
            share = f"{self.top}usr/share/postgresql/{pg}/extension/{self.name}"
            files[f"{share}.control"] = b"control"
            for _, version in self.edges:
                if self.wrong != "no schema":
                    files[f"{share}--{version}.sql"] = PREVIOUS.encode()
        packed = archives.packed(files)
        return packed[: len(packed) // 2] if self.wrong == "cut archive" else packed


def extensions(
    name: str,
) -> st.SearchStrategy[tuple[Extension, releases.Rows]]:
    """Draw an extension of this name, and the listing of its releases.

    Returns:
        The strategy; a few have nothing wrong.

    """
    return st.builds(
        lambda past, fragment, top, wrong: (
            Extension(name, past[0], fragment, top, wrong),
            past[1],
        ),
        releases.history(name),
        st.sampled_from(["", FRAGMENT]),
        st.sampled_from(["pkgroot/", ""]),
        st.sampled_from(["", "", "", *REFUSED, *FAILED]),
    )


@dataclass(frozen=True)
class World:
    """The repository, the forge and the run's arguments."""

    held: tuple[Extension, ...]
    listing: releases.Rows
    listed: int
    version: str
    manifest: str | None
    pins: str

    def answer(self, call: Call) -> Answer:
        """Answer one command.

        Returns:
            How it ends.

        """
        if call.program == "gh":
            forge = releases.Forge(self.listing, self.serve, self.listed)
            return forge.answer(call)
        return self.container(call)

    def serve(self, asset: str) -> bytes | int:
        """Serve one extension's previous tarball, or fail its download.

        Returns:
            Its bytes, or the status.

        """
        one = self.named(asset.partition("-")[0])
        return FAILED["download"] if one.wrong == "download" else one.archive()

    def named(self, name: str) -> Extension:
        """Find an extension by its name.

        Returns:
            It.

        """
        return next(one for one in self.held if one.name == name)

    def container(self, call: Call) -> Answer:
        """Play the build, the proof or the chown of the cell it is given.

        Returns:
            How it ends.

        """
        mounted: dict[str, Path] = {}
        for flag, word in itertools.pairwise(call.argv):
            if flag == "--volume":
                outside, _, inside = word.removesuffix(":ro").rpartition(":")
                mounted[inside] = Path(outside)
        match call.argv[-1]:
            case "/pgrx/upgrade-derive.sh":
                crate = next(w for w in call.argv if w.startswith("CRATE_DIR="))
                one = self.named(crate.rpartition("/")[2])
                assert (call.env["RUST_VERSION"], call.env["PGRX_VERSION"]) == (
                    "1.97.1",
                    "0.19.2",
                )
                # What the later steps know the extension by.
                (mounted["/out"].parent / "of").write_text(one.name)
                if one.wrong == "build":
                    return Answer(FAILED["build"])
                if one.wrong != "nothing built":
                    root = mounted["/out"] / "pkgroot" / "extension"
                    root.mkdir(parents=True)
                    schema = root / f"{one.name}--{self.version}.sql"
                    schema.write_text(one.candidate())
                return Answer()
            case "/pgrx/upgrade-proof.sh":
                # The proof reads the script where it was derived.
                assert (mounted["/work"] / "upgrade.sql").is_file()
                step = "proof"
            case "/work":
                step = "chown"
            case _:
                pytest.fail(f"docker is asked something else: {call.argv}")
        one = self.named((mounted["/work"] / "of").read_text())
        return Answer(FAILED[step] if one.wrong == step else 0)

    def previous(self, one: Extension) -> tuple[str, str] | None:
        """Answer an extension's predecessor.

        Returns:
            Its version and tag, or None.

        """
        return releases.model(self.listing, one.edges, one.name, self.version)

    def mapped(self, one: Extension) -> list[str]:
        """Name the majors its predecessor shipped that the mapping carries.

        Returns:
            Them, newest first.

        """
        version, tag = self.previous(one) or ("", "")
        return [
            pg
            for pg in reversed(MAPPED)
            if (tag, f"{one.name}-{version}-pg{pg}-linux-amd64.tar.gz") in self.listing
        ]


# Two extensions at most, each with releases of its own in one listing.
WORLD = st.sampled_from([(), ("demo",), ("demo",), ("demo", "demo_ext")]).flatmap(
    lambda names: st.builds(
        lambda drawn, *rest: World(
            tuple(one for one, _ in drawn),
            [row for _, rows in drawn for row in rows],
            *rest,
        ),
        st.tuples(*(extensions(name) for name in names)),
        st.sampled_from([*[0] * 9, 4]),
        # Mostly a version above every other, as a release's is.
        st.just("11.0.0") | releases.VERSION,
        st.none() | releases.VERSION,
        st.sampled_from([*[PINS] * 9, "[tools]\n"]),
    )
)


@dataclass
class Owed:
    """What a run owes: how it ends, and what it leaves."""

    end: str | int
    files: list[str]
    placed: list[Extension]
    recorded: bool


def owed(world: World) -> Owed:
    """Answer the run from the drawn world, in the order its steps come.

    Returns:
        What it owes; `files` is what is named where it ends 0.

    """
    targets = {to for one in world.held for _, to in one.edges}
    if not targets:
        return Owed(0, [], [], recorded=False)
    if world.listed:
        return Owed(world.listed, [], [], recorded=False)
    run = Owed(0, [generate.RECORD], [], recorded=True)
    if world.version in targets:
        return run
    if world.pins != PINS:
        run.end = "must be pinned in this repository's mise config"
        return run
    for one in world.held:
        prev = world.previous(one)
        if prev is None:
            continue
        run.end = one.outcome() if world.mapped(one) else "none for a PG major"
        # The chown comes after the script is placed.
        if run.end == 0 or (world.mapped(one) and one.wrong == "chown"):
            run.placed.append(one)
            sql = f"{one.crate}/sql"
            run.files.append(f"{sql}/{one.name}--{prev[0]}--{world.version}.sql")
            if one.fragment:
                run.files.append(f"{sql}/next-data.sql")
        if run.end != 0:
            break
    return run


def planted(world: World) -> dict[str, str]:
    """Write the repository.

    Returns:
        The files tracked, by their path.

    """
    files = {"mise.toml": world.pins}
    for one in world.held:
        files[f"{one.crate}/{one.name}.control"] = ""
        for script in releases.scripts(one.name, one.edges):
            files[f"{one.crate}/sql/{script}"] = ""
        if one.fragment:
            files[f"{one.crate}/sql/next-data.sql"] = f"{one.fragment}\n"
    return files


def left() -> set[str]:
    """Name the files of the working directory.

    Returns:
        Their paths.

    """
    files = (path for path in Path().rglob("*") if path.is_file())
    return {path.as_posix() for path in files if path.parts[0] != ".git"}


def recorded(world: World) -> dict[str, frozenset[str]]:
    """Answer the record: each graph's versions that a release carries.

    Returns:
        Them, by extension.

    """
    return {
        one.name: frozenset(
            version
            for edge in one.edges
            for version in edge
            if any(
                asset.startswith(f"{one.name}-{version}-pg")
                for _, asset in world.listing
            )
        )
        for one in world.held
        if one.edges
    }


def derives_in_the_newest_cell(world: World, tools: Tools) -> None:
    """Assert each download, and the build after it, is of the newest mapped major."""
    fetched = [
        call.after("--pattern")
        for call in tools.calls
        if call.argv[1:3] == ["release", "download"]
    ]
    majors: list[str] = []
    for asset in fetched:
        one = world.named(asset.partition("-")[0])
        version, _ = world.previous(one) or ("", "")
        newest = world.mapped(one)[0]
        assert asset == f"{one.name}-{version}-pg{newest}-linux-amd64.tar.gz"
        majors.append(f"PG={newest}")
    built = [
        call.after("--env")
        for call in tools.calls
        if "/pgrx/build-root.sh" in call.argv
    ]
    # The last extension reached may end between its download and its build.
    assert built in (majors, majors[:-1])


def each_failure(test: Callable[[World, str], None]) -> Callable[[World, str], None]:
    """Run a property on one upgrade ending each way, beside what is drawn.

    Returns:
        The property, an example for each thing that goes wrong and for none.

    """
    for wrong in ("", *REFUSED, *FAILED):
        one = Extension("demo", [("1.0.2", "1.2.3")], "", "pkgroot/", wrong)
        listing = [("v1.2.3", "demo-1.2.3-pg18-linux-amd64.tar.gz")]
        world = World((one,), listing, 0, "1.3.0", None, PINS)
        test = example(world, "step")(test)
    return test


# V: how the run ends and what it leaves, from the world it runs in.
@given(WORLD, st.sampled_from(["step", "clone"]))
@each_failure
def test_a_run_ends_as_its_world_owes(world: World, where: str) -> None:
    """Placed where proven, named in `files`, and nothing after a failure."""
    want = owed(world)
    argv = ["--repo=acme/demo", f"--version={world.version}"]
    argv += [f"--prev-manifest={world.manifest}"] if world.manifest else []
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "output"
        env = {"GITHUB_OUTPUT": str(output)} if where == "step" else {}
        files = planted(world)
        with (
            trees.standing(files),
            pytest.MonkeyPatch.context() as patched,
            answering(world.answer, real=["git"], **env) as tools,
        ):
            patched.setattr(tempfile, "tempdir", tmp)
            before = set(files)
            said = ended("generate-pgrx-upgrade", lambda: generate.main(argv))
            refused = isinstance(want.end, str)
            assert said.status == (1 if refused else want.end), said.err
            assert not refused or str(want.end) in said.err
            consumed = {f"{one.crate}/sql/next-data.sql" for one in want.placed}
            assert left() == (before - consumed) | {
                name
                for name in want.files
                if (name != generate.RECORD or want.recorded) and name not in consumed
            }
            for name in want.files[1:]:
                if name in consumed:
                    continue
                one = world.named(Path(name).name.partition("--")[0])
                script = Path(name).read_text()
                assert 'CREATE OR REPLACE FUNCTION "added"()' in script
                assert (FRAGMENT in script) == bool(one.fragment)
            if want.recorded:
                read = pg_upgrade_path.read_record(generate.RECORD) or {}
                carried = {name: one.versions for name, one in read.items()}
                assert carried == recorded(world)
        derives_in_the_newest_cell(world, tools)
        named = read_back(output.read_text()) if output.exists() else []
    ends = where == "step" and want.end == 0
    assert named == ([("files", " ".join(want.files))] if ends else [])


# V: any mapping is its rows in order, or a refusal.
@given(
    st.dictionaries(
        st.integers(1, 99).map(str) | st.sampled_from(["17.2", "018", "latest"]),
        st.text(max_size=8),
        max_size=5,
    )
    | toml.VALUE
)
def test_a_mapping_is_read_or_refused(build: object) -> None:
    """Newest major first, each with its image; a row for no major is refused."""
    with tempfile.TemporaryDirectory() as tmp:
        table = Path(tmp) / "pgrx-base-images.toml"
        table.write_text(toml.written({"build": build}))
        images: list[tuple[str, str]] = []
        with contextlib.suppress(findings.RefusedError):
            images = generate.build_images(table)
            assert dict(images) == build
    majors = [int(pg) for pg, _ in images]
    assert majors == sorted(majors, reverse=True)
