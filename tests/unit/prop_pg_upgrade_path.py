"""lint:pg-upgrade-path's verdict, on any tree, record and crate version (#3656).

The properties of `test_pg_upgrade_path.py`'s fixed rows, over generated
extensions: their upgrade scripts, the record the release path wrote and
what cargo answers. The command runs whole, in a planted repository
(tests/support/trees.py); `cargo` is answered in this process
(tests/support/answering.py).

- V: the command refuses exactly where an extension has a version that
  owes a path and no chain of scripts takes it to the current one,
  naming every such version; an extension with no script owes nothing.
  What owes a path is a version something was derived from, or one the
  record says a release carries.
- V: it refuses, by the extension's name, where cargo cannot say the
  crate's version, and a git that cannot list the tree ends it.
- V: a script's name is read as its two versions, or refused by name.
- T: a record read back is what was written, whatever its white space;
  one without its derivation, or that names an extension twice, is
  refused with each of its problems.
- R: any bytes are a record or a refusal, and any bytes cargo prints a
  version or a refusal.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import posixpath
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, pg_upgrade_path, tracked
from tests.support import trees
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended

if TYPE_CHECKING:
    from collections.abc import Callable

# Few versions, so graphs join up, and one a script can name that is no
# X.Y.Z.
VERSION = st.sampled_from(["1.0.0", "1.1.0", "1.2.0", "2.0.0", "next"])
EDGES = st.lists(st.tuples(VERSION, VERSION), max_size=6)
DERIVATION = "# observed: 2026-12-29\n# derived: v1.2.0\n"
PROVENANCE = "v1.2.0, observed 2026-12-29"
ERROR = f"::error::{pg_upgrade_path.TASK}: "


def refused(call: Callable[[], object]) -> list[str]:
    """Read what a call refuses with.

    Returns:
        Each refusal's words, in order; none where it refuses nothing.

    """
    said: list[str] = []
    try:
        call()
    except* findings.RefusedError as group:
        said = [str(one) for one in group.exceptions]
    return said


class Extension(NamedTuple):
    """One extension of a tree: where its crate is, and what is known of it."""

    name: str
    crate: str
    edges: list[tuple[str, str]]
    # The versions its line of the record names; None where it has no line.
    recorded: list[str] | None
    version: str


def extensions(name: str) -> st.SearchStrategy[Extension]:
    """Draw an extension of this name, alpha's crate maybe the tree's top.

    Returns:
        The strategy.

    """
    crates = [name, f"crates/{name}", f"crates/v@2/{name}"]
    return st.builds(
        Extension,
        st.just(name),
        st.sampled_from([*crates, "."] if name == "alpha" else crates),
        EDGES,
        st.none() | st.lists(VERSION, max_size=4),
        VERSION,
    )


def place(extension: Extension) -> str:
    """Name an extension's control file as git lists it.

    Returns:
        Its path from the tree's top.

    """
    return posixpath.normpath(f"{extension.crate}/{extension.name}.control")


# In the order git lists them.
TREE = (
    st
    .lists(st.sampled_from(["alpha", "beta"]), unique=True)
    .flatmap(lambda names: st.tuples(*(extensions(name) for name in names)))
    .map(lambda tree: tuple(sorted(tree, key=place)))
)


def lost(extension: Extension, *, recorded: bool) -> list[str]:
    """Answer the versions stranded, from the definition.

    Returns:
        Each that owes a path and has none, in order.

    """
    reaching = {extension.version}
    for _ in extension.edges:
        reaching |= {frm for frm, to in extension.edges if to in reaching}
    owes = {frm for frm, _ in extension.edges}
    if recorded:
        owes |= {to for _, to in extension.edges} & set(extension.recorded or [])
    return sorted(owes - reaching)


def planted(tree: tuple[Extension, ...], *, recorded: bool) -> dict[str, str]:
    """Write each control file and its scripts, and the record.

    Returns:
        The files tracked, by their path.

    """
    files: dict[str, str] = {}
    lines = ""
    for one in tree:
        files[place(one)] = ""
        scripts = [one.version, *(f"{frm}--{to}" for frm, to in one.edges)]
        for script in scripts:
            path = f"{one.crate}/sql/{one.name}--{script}.sql"
            files[posixpath.normpath(path)] = ""
        if one.recorded is not None:
            lines += " ".join([one.name, *one.recorded]) + "\n"
    if recorded:
        files[pg_upgrade_path.RECORD] = DERIVATION + lines
    return files


def machine(
    tree: tuple[Extension, ...], spelling: str, silent: str
) -> Callable[[Call], Answer]:
    """Stand cargo in: each crate's id, in one of cargo's spellings.

    Returns:
        What it answers; cargo cannot say the version of the extension
        `silent` names.

    """

    def answer(call: Call) -> Answer:
        crate = Path(call.after("--manifest-path")).parent
        one = next(one for one in tree if Path(one.crate) == crate)
        if one.name == silent:
            return Answer(101)
        spelled = spelling.format(name=one.name, version=one.version)
        return Answer(out=f"path+file:///src/{crate}{spelled}\n".encode())

    return answer


# V: refused exactly where a version is stranded, and each one named.
@given(
    TREE,
    st.sampled_from(["recorded", "unrecorded"]),
    st.sampled_from(["#{version}", "#{name}@{version}"]),
    st.sampled_from(["", "", "", "alpha", "beta"]),
)
def test_refused_exactly_where_stranded(
    tree: tuple[Extension, ...], record: str, spelling: str, silent: str
) -> None:
    """The first extension that is refused ends the run."""
    recorded = record == "recorded"
    owed = [one for one in tree if one.edges]
    ends = [one for one in owed if one.name == silent or lost(one, recorded=recorded)]
    with (
        trees.standing(planted(tree, recorded=recorded)),
        answering(machine(tree, spelling, silent), real=["git"]),
    ):
        said = ended(pg_upgrade_path.TASK, lambda: pg_upgrade_path.main([]))
    assert said.status == (1 if ends else 0), said.err
    if ends and ends[0].name == silent:
        assert said.err == (
            f"{ERROR}could not resolve the {silent} crate version"
            f" from {Path(ends[0].crate)}/Cargo.toml\n"
        )
    elif ends:
        stranded = " ".join(lost(ends[0], recorded=recorded))
        assert (
            f"{ERROR}no ALTER EXTENSION UPDATE path to {ends[0].version}"
            f" from: {stranded}\n"
        ) in said.err
    judged = owed[: owed.index(ends[0])] if ends else owed
    for one in judged:
        for frm, to in one.edges:
            assert f"ok  {one.name}--{frm}--{to}.sql\n" in said.out
        # Only a line of the record lets the check speak of publication.
        known = recorded and one.recorded is not None
        assert (f"every installable {one.name} version" in said.out) == known


# V: git's failure is the command's, never an empty tree.
@given(st.integers(1, 255))
def test_a_tree_git_cannot_list_ends_the_check(status: int) -> None:
    """No listing is not no extension."""
    with (
        answering(lambda _: Answer(status)),
        pytest.raises(tracked.GitUnanswerableError, match=f"exit {status}"),
    ):
        pg_upgrade_path.main([])


HALF = st.from_regex(r"[0-9a-z.+-]{1,6}", fullmatch=True)


# V: any script name is an edge or a refusal that names it.
@given(st.text(max_size=12) | st.builds("demo--{}--{}.sql".format, HALF, HALF))
@example("demo--1.0.0.sql")
@example("demo--1.0.0--1.1.0.sql")
def test_a_script_name_is_an_edge_or_refused(name: str) -> None:
    """The first `--` that leaves two versions parts them."""
    shown = Path(name).name
    whole = shown.removeprefix("demo--").removesuffix(".sql")
    # A version holds one character at least, so the first one's end is
    # looked for after that.
    head, _, to = whole[1:].partition("--")
    frm = whole[:1] + head
    if to and shown == f"demo--{whole}.sql" and "\n" not in shown:
        graph = pg_upgrade_path.Graph("demo", [name])
        assert graph.edges == {frm: [to]}
        assert (graph.released, graph.targets) == ({frm}, {to})
    else:
        assert refused(lambda: pg_upgrade_path.Graph("demo", [name])) == [
            f"cannot parse upgrade script name: {shown}",
            "expected demo--<from>--<to>.sql",
        ]


SPACE = st.sampled_from([" ", "  ", "\t"])


# T: the record is what was written, or each of its problems.
@given(
    st.lists(
        st.tuples(
            st.sampled_from(["alpha", "beta", "gamma"]), st.lists(VERSION), SPACE
        ),
        max_size=4,
    ),
    st.sampled_from([
        DERIVATION,
        "# observed: 2026-12-29\n",
        "#derived:v1.2.0\n#  observed :  2026-12-29\n",
        "# observed:\n# derived: v1.2.0\n",
        "# a note\n\n",
    ]),
)
def test_a_record_is_read_back_or_refused(
    lines: list[tuple[str, list[str], str]], head: str
) -> None:
    """Every version of every extension, with the derivation said beside it."""
    body = "".join(
        f"{space.join([name, *versions])}{space}\n\n" for name, versions, space in lines
    )
    names = [name for name, _, _ in lines]
    twice = [name for at, name in enumerate(names) if name in names[:at]]
    derived = "2026-12-29" in head and "v1.2.0" in head
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / pg_upgrade_path.RECORD
        path.write_text(head + body)
        if derived and not twice:
            assert pg_upgrade_path.read_record(str(path)) == {
                name: pg_upgrade_path.Installable(frozenset(versions), PROVENANCE)
                for name, versions, _ in lines
            }
            return
        said = refused(lambda: pg_upgrade_path.read_record(str(path)))
    named = [line.rpartition(": ")[2] for line in said if "named twice" in line]
    assert named == [f"{name} is named twice" for name in twice]
    assert any("derivation" in line for line in said) == (not derived)


# R: no record ends in another exception.
@given(st.binary() | st.text().map(str.encode))
def test_any_bytes_are_a_record_or_refused(data: bytes) -> None:
    """What is read names an extension for each entry."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / pg_upgrade_path.RECORD
        path.write_bytes(DERIVATION.encode() + data)
        read: dict[str, pg_upgrade_path.Installable] | None = {}
        with contextlib.suppress(findings.RefusedError):
            read = pg_upgrade_path.read_record(str(path))
    assert read is not None
    assert all(read)


# R: nor does what cargo prints.
@given(st.binary() | st.text().map(str.encode), st.sampled_from([0, 0, 101]))
def test_any_answer_of_cargo_is_a_version_or_refused(out: bytes, status: int) -> None:
    """None where cargo failed, whatever it printed; else one of its own words."""
    version = ""
    with (
        contextlib.suppress(findings.RefusedError),
        answering(lambda _: Answer(status, out)),
    ):
        version = pg_upgrade_path.crate_version("crate")
    assert not (status and version)
    assert version in out.decode(errors="replace").replace("\r\n", "\n").replace(
        "\r", "\n"
    )
