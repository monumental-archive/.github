"""pg_schema.py's normalised surface, on schemas nobody wrote down.

The properties of `test_pg_schema.py`'s fixed rows (#1548), over
generated `cargo pgrx schema` output:

- Idempotence (I): normalising a normalised surface changes nothing.
- Invariance (V): the order of statements, pgrx's source-location
  comments, block comments and whitespace never change the surface;
  changing one statement's text, inside a quote or out of it, always
  does.
- Refusal (R): `surface` reads any bytes and answers with a surface or
  the one refusal, carrying its words, never a traceback.
- Invariance (V): `check` finds nothing exactly when a snapshot is
  tracked and reads as the surface generated; each side that cannot be
  read is its own refusal, both of them in one run (#3666).
- Invariance (V): both commands, over any workspace, judge every pgrx
  extension: they are green exactly when each one's schema was generated
  and its snapshot matched or was written, and otherwise end with the
  first red's status. git and cargo answer in this process
  (tests/support/answering.py).

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import assume, example, given
from hypothesis import strategies as st

from belt import findings, pgrx_env, pgrx_postgres
from belt import pg_schema as ps
from tests.support import git_lists
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_cargo_metadata import WORKSPACES, Package, Workspace

if TYPE_CHECKING:
    from collections.abc import Generator

# What a quote holds: what means something outside one.
HELD = st.text("aB ,;()[]'\"-/*$=\n", max_size=8)
# A word of a statement, one token or a bracket closed. ATOMIC opens a
# body that holds semicolons, and this property writes none.
WORD = st.one_of(
    st.from_regex(r"[A-Za-z0-9_]{1,8}", fullmatch=True).filter(
        lambda word: word.lower() != "atomic"
    ),
    HELD.map(lambda held: "'" + held.replace("'", "''") + "'"),
    HELD.map(lambda held: '"' + held.replace('"', '""') + '"'),
    HELD.map(lambda held: f"$a${held.replace('$', '')}$a$"),
    HELD.map(lambda held: "f(a, '" + held.replace("'", "''") + "')"),
)
STATEMENT = st.lists(WORD, min_size=1, max_size=5)
COMMENTS = ["-- it's; src/lib.rs:33\n", "/* it's /* nested; */ ( */", "/*\n multi\n*/"]
GAP = st.sampled_from([" ", "\n", "\t", "  \n  ", *COMMENTS])
COMMENT = st.sampled_from(["", *COMMENTS])


def draw_spelt(draw: st.DrawFn, statements: list[list[str]]) -> str:
    """Write statements in any order, with comments and whitespace.

    Returns:
        Raw SQL text.

    """
    order = draw(st.permutations(statements))
    out: list[str] = []
    for words in order:
        out.extend((
            draw(COMMENT),
            draw(GAP).join(words),
            draw(GAP) + ";" + draw(GAP),
        ))
    return "".join(out)


spelt = st.composite(draw_spelt)


# The surface is the set of statements, nothing else.
@given(
    st.text(max_size=300)
    | st.lists(
        st.sampled_from([
            *("a", " ", ";", "\n", "\r", "-", "--", "/", "*", "/*", "*/", "\\"),
            *("'", '"', "E'", "U&", "$", "$a$", "(", ")", "BEGIN ATOMIC ", "END"),
        ]),
        max_size=25,
    ).map("".join)
)
@example("a /* x */ - - b;")
@example("/--x\n*;")
def test_twice_is_once(text: str) -> None:
    """A normalised surface is its own normal form, or none is made."""
    with contextlib.suppress(findings.RefusedError):
        once = ps.normalise(text)
        assert ps.normalise(once) == once


@given(st.data(), st.lists(STATEMENT, min_size=1, max_size=6))
def test_spelling_does_not_matter(
    data: st.DataObject, statements: list[list[str]]
) -> None:
    """Two spellings of the same statements are one surface."""
    one = data.draw(spelt(statements))
    two = data.draw(spelt(statements))
    assert ps.normalise(one) == ps.normalise(two)
    expected = "\n".join(sorted(" ".join(s) + ";" for s in statements)) + "\n"
    assert ps.normalise(one) == expected


@given(st.data(), st.lists(STATEMENT, min_size=1, max_size=6), WORD)
def test_a_changed_statement_changes_it(
    data: st.DataObject, statements: list[list[str]], word: str
) -> None:
    """A word more, or another in one's place, is a different surface."""
    changed = [list(s) for s in statements]
    one = data.draw(st.sampled_from(changed))
    at = data.draw(st.integers(0, len(one)))
    assume(one[at:] != [word, *one[at + 1 :]])
    one[at : at + 1] = [word]
    assert ps.normalise(data.draw(spelt(statements))) != ps.normalise(
        data.draw(spelt(changed))
    )


# Any generated file: a surface, or a refusal by name.
@given(st.binary(max_size=200))
@example(b"\xff;")
@example(b"-- only a comment\n")
@example(b"SELECT 'a;")
def test_surface_answers_any_bytes(data: bytes) -> None:
    """A non-empty surface, or the refusal naming the generated schema."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "raw.sql"
        path.write_bytes(data)
        try:
            got = ps.surface(str(path))
        except findings.RefusedError as refused:
            said = (refused.subject, str(refused))
            assert said == ("", "the generated schema normalised to nothing") or (
                said[0] == str(path)
                and said[1].startswith("cannot read the generated schema: ")
            ), said
        else:
            assert got.endswith(";\n")


# A file's bytes, or none there: a surface, a comment, no text, or a
# text that ends inside a statement.
UNREAD = (None, b"\xff;", b"CREATE FUNCTION f(a TEXT DEFAULT ';")
BYTES = st.sampled_from([
    b"CREATE FUNCTION f();\n",
    b"-- src/lib.rs:3\nCREATE  FUNCTION f();",
    b"CREATE FUNCTION g();\n",
    b"-- only a comment\n",
    *UNREAD,
])


def read(data: bytes | None) -> str | None:
    """Read a file's bytes as the surface they are.

    Returns:
        The surface; None where they are none.

    """
    if data is None or data in UNREAD:
        return None
    return ps.normalise(data.decode()) or None


@given(raw=BYTES, snapshot=BYTES, tracked=st.sampled_from([0, 0, 0, 1]))
def test_nothing_is_found_when_the_two_are_one(
    raw: bytes | None, snapshot: bytes | None, tracked: int
) -> None:
    """Else a refusal for each side that cannot be read, or that they differ."""
    with tempfile.TemporaryDirectory() as scratch:
        generated, recorded = Path(scratch, "raw.sql"), Path(scratch, "schema.sql")
        for path, data in ((generated, raw), (recorded, snapshot)):
            if data is not None:
                path.write_bytes(data)
        with answering(
            lambda call: git_lists.holds(call, tracked=not tracked)
        ) as tools:
            found = ps.check(str(generated), str(recorded))
    unread = bool(tracked) or snapshot in UNREAD
    surface = read(raw)
    if unread or surface is None:
        assert len(found) == unread + (surface is None)
        assert tools.out == ""
        return
    differs = snapshot != surface.encode()
    assert len(found) == differs
    assert tools.out.startswith("--- ") is differs


@dataclass(frozen=True)
class Extension:
    """One pgrx extension: what cargo makes of it, and what is recorded."""

    package: Package
    # cargo's status, and the schema it wrote.
    built: int
    schema: bytes | None
    snapshot: bytes | None

    @property
    def path(self) -> str:
        """Its snapshot's path from the tree's top."""
        return str(Path(self.package.directory, "schema.snapshot.sql"))

    def red(self, mode: str) -> int:
        """Say how a command over it ends.

        Returns:
            cargo's status, else 1 where the snapshot is not held or written.

        """
        surface = read(self.schema)
        held = surface is not None
        if mode == "check" and surface is not None:
            held = self.snapshot == surface.encode()
        return self.built or int(not held)


@dataclass(frozen=True)
class Tree:
    """A workspace, its extensions, and a snapshot that is beside none."""

    workspace: Workspace
    extensions: dict[str, Extension]
    stray: bool

    def plant(self) -> None:
        """Write each snapshot that is there."""
        for each in self.extensions.values():
            Path(each.path).parent.mkdir(parents=True, exist_ok=True)
            if each.snapshot is not None:
                Path(each.path).write_bytes(each.snapshot)

    def tracked(self, call: Call) -> Answer:
        """List one snapshot where it is tracked, or the files.

        Returns:
            The listing.

        """
        snapshots = {each.path: each.snapshot for each in self.extensions.values()}
        if "--literal-pathspecs" in call.argv:
            held = [path for path, said in snapshots.items() if said is not None]
            return git_lists.listed(call, held)
        files = ["Cargo.toml"]
        if "*.sql" in call.argv:
            files = ["a.sql", *snapshots, *["other/schema.snapshot.sql"] * self.stray]
        return git_lists.listed(call, files)

    def answer(self, call: Call) -> Answer:
        """Answer for git, mise and cargo.

        Returns:
            What each prints; a schema is written where cargo is told.

        """
        if call.program == "git":
            return self.tracked(call)
        if call.program == "mise":
            return Answer(out=b"[]")
        if call.argv[1] == "metadata":
            return Answer(out=json.dumps(self.workspace.document()).encode())
        each = self.extensions[call.after("--package")]
        assert call.argv[1:4] == ["pgrx", "schema", f"pg{each.package.majors[-1]}"]
        if each.schema is not None:
            Path(call.after("--out")).write_bytes(each.schema)
        return Answer(each.built)


def draw_tree(draw: st.DrawFn) -> Tree:
    """Draw a workspace, and what is found for each of its extensions.

    Returns:
        The tree: most extensions compile, to the snapshot recorded.

    """
    workspace = draw(WORKSPACES)
    held = st.just(b"CREATE FUNCTION f();\n") | BYTES
    return Tree(
        workspace,
        {
            package.name: Extension(
                package, draw(st.sampled_from([0, 0, 0, 101])), draw(held), draw(held)
            )
            for package in workspace.members
            if package.majors
        },
        draw(st.sampled_from([False, False, True])),
    )


@pytest.fixture(scope="module")
def postgres() -> Generator[None]:
    """Have every major of Postgres, which belt/pgrx_env.py's own rows hold.

    Yields:
        Nothing.

    """
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(pgrx_env, "check", lambda *_: {})
        patched.setattr(pgrx_env, "major_env", lambda *_: {})
        patched.setattr(pgrx_postgres, "resolved", lambda *_: [])
        yield


@pytest.mark.usefixtures("postgres")
@given(
    tree=st.composite(draw_tree)(),
    mode=st.sampled_from(["check", "write"]),
    tool=st.sampled_from([True, True, True, False]),
)
def test_every_extension_is_judged(*, tree: Tree, mode: str, tool: bool) -> None:
    """Green when every one held; a crate that is no extension is never compiled."""
    owned = [*tree.extensions.values()]
    stray = tree.stray and mode == "check"
    with tempfile.TemporaryDirectory() as scratch, contextlib.chdir(scratch):
        tree.plant()
        if tool:
            Path("bin").mkdir()
            Path("bin", "cargo-pgrx").touch(0o755)
        with answering(tree.answer, PATH=f"{scratch}/bin") as tools:
            status = outcome(lambda: ps.main([mode]))
        if isinstance(status, findings.RefusedError):
            assert (stray and not owned) or (owned and not tool)
            return
        assert tool or not owned
        assert status == next((red for e in owned if (red := e.red(mode))), 0)
        for each in owned if mode == "write" else []:
            surface = read(each.schema)
            if not each.built and surface is not None:
                assert Path(each.path).read_text() == surface
    compiled = [c.after("--package") for c in tools.calls if "schema" in c.argv]
    assert compiled == [*tree.extensions]
    assert ("is beside no pgrx extension" in tools.err) is stray


@given(mode=st.sampled_from(["check", "write"]), stray=st.booleans())
def test_a_tree_with_no_cargo_toml_holds_no_snapshot(*, mode: str, stray: bool) -> None:
    """A tracked one is refused by the check; nothing else is asked."""

    def answer(call: Call) -> Answer:
        found = stray and "*.sql" in call.argv
        return git_lists.listed(call, ["schema.snapshot.sql"] if found else [])

    with answering(answer) as tools:
        status = outcome(lambda: ps.main([mode]))
    assert isinstance(status, findings.RefusedError) is (stray and mode == "check")
    assert isinstance(status, findings.RefusedError) or status == 0
    assert set(tools.programs()) == {"git"}
