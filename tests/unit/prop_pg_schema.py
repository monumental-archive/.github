"""pg_schema.py's normalised surface, on schemas nobody wrote down.

The properties of `test_pg_schema.py`'s fixed rows (#1548), over
generated `cargo pgrx schema` output:

- Idempotence (I): normalising a normalised surface changes nothing.
- Invariance (V): the order of statements, pgrx's source-location
  comments, block comments and whitespace never change the surface;
  changing one statement's text always does.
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

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, pgrx_env, pgrx_postgres
from belt import pg_schema as ps
from tests.support.answering import Answer, Call, answering
from tests.support.prop_cargo_metadata import WORKSPACES, Workspace

WORD = st.from_regex(r"[A-Za-z0-9_(),'\"]{1,8}", fullmatch=True)
STATEMENT = st.lists(WORD, min_size=1, max_size=5)
GAP = st.sampled_from([" ", "\n", "\t", "  \n  "])
COMMENT = st.sampled_from([
    "",
    "-- src/lib.rs:33\n",
    "/* generated */",
    "/*\n multi\n*/",
])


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
@given(st.text(max_size=300))
@example("a /* x */ - - b;")
@example("/--x\n*;")
def test_twice_is_once(text: str) -> None:
    """A normalised surface is its own normal form."""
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
    """Appending a word to one statement is a different surface."""
    changed = [list(s) for s in statements]
    changed[data.draw(st.integers(0, len(changed) - 1))].append(word)
    assert ps.normalise(data.draw(spelt(statements))) != ps.normalise(
        data.draw(spelt(changed))
    )


# Any generated file: a surface, or a refusal by name.
@given(st.binary(max_size=200))
@example(b"\xff;")
@example(b"-- only a comment\n")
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


# A file's bytes, or none there: a surface, a comment, or no text.
BYTES = st.sampled_from([
    None,
    b"CREATE FUNCTION f();\n",
    b"-- src/lib.rs:3\nCREATE  FUNCTION f();",
    b"CREATE FUNCTION g();\n",
    b"-- only a comment\n",
    b"\xff;",
])


def read(data: bytes | None) -> str | None:
    """Read a file's bytes as the surface they are.

    Returns:
        The surface; None where they are none.

    """
    if data is None or data == b"\xff;":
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
        with answering(lambda _: Answer(tracked)) as tools:
            found = ps.check(str(generated), str(recorded))
    unread = bool(tracked) or snapshot is None or snapshot == b"\xff;"
    if unread or read(raw) is None:
        assert len(found) == unread + (read(raw) is None)
        assert tools.out == ""
        return
    differs = snapshot is not None and snapshot.decode() != read(raw)
    assert len(found) == differs
    assert tools.out.startswith("--- ") is differs


@dataclass(frozen=True)
class Drawn:
    """What each extension's schema and snapshot hold, by the crate's name."""

    # cargo's status, and the schema it wrote.
    built: dict[str, tuple[int, bytes | None]]
    snapshots: dict[str, bytes | None]


def draw_run(draw: st.DrawFn) -> tuple[Workspace, Drawn]:
    """Draw a workspace, and what is found for each of its extensions.

    Returns:
        The two.

    """
    workspace = draw(WORKSPACES)
    names = [p.name for p in workspace.members if p.majors]
    # Mostly one that compiles, and a snapshot that matches it.
    good = b"CREATE FUNCTION f();\n"
    built = st.tuples(st.sampled_from([0, 0, 0, 101]), st.just(good) | BYTES)
    return workspace, Drawn(
        {name: draw(built) for name in names},
        {name: draw(st.just(good) | BYTES) for name in names},
    )


@given(
    drawn=st.composite(draw_run)(),
    mode=st.sampled_from(["check", "write"]),
    stray=st.sampled_from([False, False, True]),
    tool=st.sampled_from([True, True, True, False]),
    manifests=st.sampled_from([True, True, True, False]),
)
def test_every_extension_is_judged(
    *,
    drawn: tuple[Workspace, Drawn],
    mode: str,
    stray: bool,
    tool: bool,
    manifests: bool,
) -> None:
    """Green when every one held; a crate that is no extension is never compiled."""
    workspace, found = drawn
    owned = {p.name: p for p in workspace.members if p.majors} if manifests else {}
    paths = {
        name: str(Path(package.directory, "schema.snapshot.sql"))
        for name, package in owned.items()
    }
    listed = ["other/schema.snapshot.sql"] if stray else []

    def answer(call: Call) -> Answer:
        if call.argv[:2] == ["git", "ls-files"]:
            if "--error-unmatch" in call.argv:
                name = next(n for n, path in paths.items() if path == call.argv[-1])
                return Answer(found.snapshots[name] is None)
            files = [*listed, *paths.values(), "a.sql"]
            if "*.sql" not in call.argv:
                files = ["Cargo.toml"] if manifests else []
            return Answer(out="".join(f"{name}\0" for name in files).encode())
        if call.argv[:2] == ["cargo", "metadata"]:
            return Answer(out=json.dumps(workspace.document()).encode())
        if call.program == "mise":
            return Answer(out=b"[]")
        assert call.argv[:3] == ["cargo", "pgrx", "schema"]
        name = call.after("--package")
        assert call.argv[3] == f"pg{owned[name].majors[-1]}"
        status, schema = found.built[name]
        if schema is not None:
            Path(call.after("--out")).write_bytes(schema)
        return Answer(status)

    with (
        tempfile.TemporaryDirectory() as scratch,
        contextlib.chdir(scratch),
        pytest.MonkeyPatch.context() as patched,
    ):
        if tool:
            Path("bin").mkdir()
            Path("bin", "cargo-pgrx").touch(0o755)
        for name, path in paths.items():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            data = found.snapshots[name]
            if data is not None:
                Path(path).write_bytes(data)
        patched.setattr(pgrx_env, "check", lambda *_: {})
        patched.setattr(pgrx_env, "major_env", lambda *_: {})
        patched.setattr(pgrx_postgres, "resolved", lambda *_: [])
        with answering(answer, PATH=f"{scratch}/bin") as tools:
            refused = (stray and mode == "check" and not owned) or (
                bool(owned) and not tool
            )
            if refused:
                with pytest.raises(findings.RefusedError):
                    ps.main([mode])
                return
            status = ps.main([mode])
        first = 0
        for name in owned:
            built, schema = found.built[name]
            held, surface = found.snapshots[name], read(schema)
            matched = held is not None and surface is not None
            if mode == "check":
                matched = matched and held == (surface or "").encode()
            else:
                matched = surface is not None
                if not built and surface is not None:
                    assert Path(paths[name]).read_text() == surface
            first = first or built or int(not matched)
    assert status == first
    compiled = [c.after("--package") for c in tools.calls if "schema" in c.argv]
    assert compiled == list(owned)
    strays = "is beside no pgrx extension" in tools.err
    assert strays is (stray and mode == "check")
