"""upgrade_script.py's derivation, on any two schemas pgrx could write (#3656).

The properties of `test_upgrade_script.py`'s fixed rows. A drawn schema
is a list of objects laid out as pgrx lays them out: banners, `-- src`
lines, its double space after CREATE, any white space between words.
What it quotes, names, literals and bodies alike, holds the commas,
brackets, semicolons, comment marks and runs of spaces that mean
something outside a quote.
Each object is drawn once for both schemas: absent from one, the same in
both or changed, so what the upgrade owes is known without reading SQL.

- V: the upgrade drops what is gone, functions and named objects alike,
  in reverse creation order; creates what is new and replaces what
  changed, in creation order, a function first dropped where its return
  type moved; and names each change it cannot derive.
- V: a schema laid out again is the same schema: nothing to do.
- V: `write` writes the script exactly where every change is derived or
  the author's fragment declares the rest, and the fragment is in it;
  otherwise it writes nothing and refuses each change by name.
- V: the psql guard is one line within the column rule, or the
  extension's name is refused.
- V: the floor block is dropped where it leads the previous
  schema, and refused anywhere else, in either schema.
- V: the statements split from a schema, joined, are its tokens, and the
  tokens of any text, joined, are the text.
- R: any two texts, made of the words the reader looks for or of
  anything at all, are derived or refused in the belt's own words.

The drawn schemas define no function twice: that is a refusal, which
`test_upgrade_script.py` holds.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import dataclasses
import io
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, sql_tokens
from belt.release.pgrx import upgrade_script as upgrade

RELEASE = upgrade.Release("demo", "1.0.0", "1.1.0")
WORD = st.from_regex(r"[a-z][a-z0-9_]{0,5}", fullmatch=True)
TYPE = st.sampled_from(["INT", "TEXT", "VARCHAR(10)", "numeric(4, 2)", "INT[]"])
# A name, quoted where PostgreSQL's quote_ident quotes it. Two may differ
# by case alone.
UNQUOTED = re.compile(r"[a-z][a-z0-9_]*")
NAME = WORD | st.text("aAbB ,;()[]'\"-/*$=.", min_size=1, max_size=6)
# White space between two words, a comment among it, and what pgrx puts
# before a statement.
COMMENTS = ["/* i32 */", "/* it's /* nested; */ ( */", "-- it's; (\n"]
GAP = st.sampled_from([" ", "  ", "\n", "\n\t", *(f" {one} " for one in COMMENTS)])
LEAD = st.lists(
    st.sampled_from([
        "\n",
        "-- src/lib.rs:6\n",
        "  -- demo::f;\n",
        "/* <begin connected objects> */\n",
        "/*/ a banner\n of two lines */",
    ]),
    max_size=3,
).map("".join)
DEFAULTS = [
    "",
    " DEFAULT 1",
    " default f(1, 2)",
    " = 1",
    " DEFAULT 'x,y'",
    " DEFAULT ARRAY[1, 2]",
    " DEFAULT ARRAY['a)', $$]($$]",
    " DEFAULT E'it\\'s, ('",
    " DEFAULT ', DEFAULT '' -- ('",
]
BODY = st.sampled_from([
    "AS 'MODULE_PATHNAME', 'f_wrapper'",
    "AS $$ SELECT 1 $$",
    "AS $$ SELECT  1 $$",
    "AS $$ SELECT 1 -- it's; $$",
    "AS $body$\nBEGIN\n  RETURN $1;\nEND;\n$body$",
    "BEGIN ATOMIC SELECT 1; SELECT CASE WHEN true THEN 1 END; END",
])
# The last word of an object that changed: some differ in a literal alone.
MOVED = st.sampled_from(["moved", "'a b'", "'a  b'", "'a /* b */'", "'a; b'"])


def quoted(name: str) -> str:
    """Quote a name as PostgreSQL does.

    Returns:
        It, in double quotes.

    """
    return '"' + name.replace('"', '""') + '"'


@dataclass(frozen=True)
class Function:
    """A function: what names it, and what a release may change."""

    create: str
    name: str
    args: tuple[tuple[str, str], ...]
    defaults: tuple[str, ...]
    returns: str
    body: str

    @property
    def drop(self) -> str:
        """The statement that drops it: its arguments without their defaults."""
        args = ", ".join(f"{name} {kind}" for name, kind in self.args)
        return f"DROP FUNCTION {quoted(self.name)}({args});"

    def words(self) -> list[str]:
        """Spell the statement, cut where white space may go.

        Returns:
            The words.

        """
        args = [
            f"{name} {kind}{default}"
            for (name, kind), default in zip(self.args, self.defaults, strict=True)
        ]
        head = f"{quoted(self.name)}({', '.join(args)})"
        tail = ["RETURNS", self.returns, "STRICT LANGUAGE", "c", self.body]
        return [self.create, head, *tail]


@dataclass(frozen=True)
class Other:
    """Any other statement: its class, what names it, and its words."""

    kind: str
    key: str
    spelled: tuple[str, ...]

    def words(self) -> list[str]:
        """Spell the statement, cut where white space may go.

        Returns:
            The words.

        """
        return [*self.spelled]


Object = Function | Other


def functions(name: str) -> st.SearchStrategy[Function]:
    """Draw a function of this name.

    Returns:
        The strategy.

    """
    args = st.lists(st.tuples(WORD, TYPE), max_size=3).map(tuple)
    return args.flatmap(
        lambda drawn: st.builds(
            Function,
            st.sampled_from(["CREATE  FUNCTION", "CREATE OR REPLACE FUNCTION"]),
            st.just(name),
            st.just(drawn),
            st.tuples(*(st.sampled_from(DEFAULTS) for _ in drawn)),
            TYPE,
            BODY,
        )
    )


def others(name: str) -> st.SearchStrategy[Other]:
    """Draw a named object, a replayed statement or an opaque one of this name.

    Returns:
        The strategy.

    """
    name = name if UNQUOTED.fullmatch(name) else quoted(name)
    named = st.builds(
        lambda kind, rest: Other(
            "named",
            f"{kind.removeprefix('UNLOGGED ')} {name}",
            ("CREATE", *kind.split(), name, *rest),
        ),
        st.sampled_from([
            "TYPE",
            "SCHEMA",
            "TABLE",
            "UNLOGGED TABLE",
            "VIEW",
            "SEQUENCE",
        ]),
        st.sampled_from([
            (),
            ("AS (a INT)",),
            ("AS (a TEXT, b INT)",),
            ("AS", "'a;  b'"),
        ]),
    )
    replayed = st.builds(
        lambda verb, rest: Other("replay", name, (*verb, name, rest)),
        st.sampled_from([
            ("COMMENT", "ON", "TABLE"),
            ("GRANT", "SELECT", "ON"),
            ("REVOKE", "ALL", "ON"),
        ]),
        st.sampled_from(["IS 'one'", "IS 'two'"]),
    )
    opaque = st.builds(
        lambda rest: Other("opaque", name, rest),
        st.sampled_from([
            ("INSERT", "INTO", name, "VALUES (1)"),
            ("ALTER", "TABLE", name, "ADD b INT"),
            # A tag no name holds: `$$` in one would end the body.
            ("DO", f"$do$ BEGIN PERFORM {name}; END $do$"),
        ]),
    )
    return st.one_of(named, replayed, opaque)


@dataclass(frozen=True)
class Slot:
    """One object of the two schemas: as the first has it, and the second."""

    prev: Object | None
    new: Object | None


def slots(name: str) -> st.SearchStrategy[Slot]:
    """Draw one object of this name, for either schema or both.

    A function that changed moved its body, and its return type or not.
    Any other object that changed moved its last word.

    Returns:
        The strategy.

    """
    drawn = functions(name) | others(name)
    return st.one_of(
        drawn.map(lambda one: Slot(one, None)),
        drawn.map(lambda one: Slot(None, one)),
        drawn.map(lambda one: Slot(one, one)),
        st.builds(
            lambda one, returns, body: Slot(
                one, dataclasses.replace(one, returns=returns or one.returns, body=body)
            ),
            functions(name),
            st.none() | TYPE,
            BODY,
        ),
        st.builds(
            lambda one, last: Slot(
                *(dataclasses.replace(one, spelled=(*one.spelled, w)) for w in last)
            ),
            others(name),
            st.lists(MOVED, unique=True, min_size=2, max_size=2),
        ),
    )


# One object a name, so no two of a schema are one.
SLOTS = st.lists(NAME, unique=True, max_size=5).flatmap(
    lambda names: st.tuples(*(slots(name) for name in names))
)


def laid(data: st.DataObject, drawn: list[Object]) -> str:
    """Lay a schema out as pgrx could.

    Returns:
        Its text.

    """
    text = ""
    for one in drawn:
        first, *rest = one.words()
        spaced = "".join(data.draw(GAP) + word for word in rest)
        end = data.draw(st.sampled_from([";\n", "; \n"]))
        text += f"{data.draw(LEAD)}{first}{spaced}{end}"
    return text + data.draw(LEAD)


def plain(text: str) -> str:
    """Read a statement by its words alone.

    Returns:
        It, comments dropped and each run of white space one space.

    """
    for comment in COMMENTS:
        text = text.replace(comment, " ")
    return " ".join(text.split())


def owed(drawn: tuple[Slot, ...]) -> tuple[list[str], list[str], int]:
    """Answer what the upgrade owes, from the slots and not from SQL.

    Returns:
        The drops and the body, by their words, and how many changes no
        two schemas derive.

    """
    drops: list[str] = []
    body: list[str] = []
    underived = 0
    for slot in drawn:
        prev, new = slot.prev, slot.new
        if prev == new:
            continue
        if isinstance(new, Function):
            if isinstance(prev, Function) and prev.returns != new.returns:
                body.append(new.drop)
            replaced = dataclasses.replace(new, create="CREATE OR REPLACE FUNCTION")
            body.append(" ".join(replaced.words()) + ";")
        elif isinstance(prev, Function):
            drops.append(prev.drop)
        elif isinstance(prev, Other) and new is None:
            underived += prev.kind == "opaque"
            if prev.kind == "named":
                drops.append(f"DROP {prev.key};")
        elif new is not None:
            if new.kind == "replay" or (new.kind == "named" and prev is None):
                body.append(" ".join(new.words()) + ";")
            else:
                # An opaque statement that changed is one gone and one new.
                underived += 1 + (new.kind == "opaque" and prev is not None)
    return drops[::-1], body, underived


def pair(data: st.DataObject, drawn: tuple[Slot, ...]) -> tuple[str, str]:
    """Lay both schemas of the drawn slots out.

    Returns:
        The previous schema's text and the candidate's.

    """
    prev = laid(data, [slot.prev for slot in drawn if slot.prev])
    return prev, laid(data, [slot.new for slot in drawn if slot.new])


# V: the drops, the body and the count of what is left are the slots'.
@given(st.data(), SLOTS)
def test_the_upgrade_is_what_the_schemas_owe(
    data: st.DataObject, drawn: tuple[Slot, ...]
) -> None:
    """Each statement by its words, in the order it must run."""
    diff = upgrade.derive(*pair(data, drawn), RELEASE)
    drops, body, underived = owed(drawn)
    assert [plain(line) for line in diff.drops] == [plain(line) for line in drops]
    assert [plain(line) for line in diff.body] == [plain(line) for line in body]
    assert len(diff.failures) == underived, diff.failures


# V: only the words are compared.
@given(st.data(), SLOTS)
def test_a_schema_laid_out_again_owes_nothing(
    data: st.DataObject, drawn: tuple[Slot, ...]
) -> None:
    """Banners, `-- src` lines and white space are no change."""
    same = tuple(Slot(slot.prev or slot.new, slot.prev or slot.new) for slot in drawn)
    assert upgrade.derive(*pair(data, same), RELEASE) == upgrade.Diff()


# V: splitting a schema loses nothing and moves nothing.
@given(st.data(), SLOTS)
def test_the_statements_joined_are_the_schema(
    data: st.DataObject, drawn: tuple[Slot, ...]
) -> None:
    """One statement an object, and every token of the schema in one."""
    objects = [one for slot in drawn if (one := slot.prev or slot.new)]
    text = laid(data, objects)
    stmts = sql_tokens.split_statements(text)
    assert len(stmts) == len(objects)
    end = sql_tokens.Token(sql_tokens.Kind.OTHER, ";")
    joined = [token for stmt in stmts for token in (*stmt, end) if not token.blank]
    assert joined == [token for token in sql_tokens.tokens(text) if not token.blank]


# V: a script, or each change it lacks by name.
@given(st.data(), SLOTS, st.none() | st.text(st.characters(codec="ascii")))
def test_a_script_is_written_or_each_change_refused(
    data: st.DataObject, drawn: tuple[Slot, ...], fragment: str | None
) -> None:
    """The author's fragment, however empty, declares what is left."""
    prev, new = pair(data, drawn)
    drops, body, underived = owed(drawn)
    with (
        tempfile.TemporaryDirectory() as tmp,
        contextlib.redirect_stderr(io.StringIO()) as err,
    ):
        root = Path(tmp)
        (root / "prev.sql").write_text(prev)
        (root / "new.sql").write_text(new)
        author = None
        if fragment is not None:
            author = root / "next-data.sql"
            author.write_text(fragment, newline="")
        out = root / "upgrade.sql"
        files = (root / "prev.sql", root / "new.sql", out, author)
        if underived and fragment is None:
            with pytest.RaisesGroup(*[findings.RefusedError] * underived):
                upgrade.write(RELEASE, *files)
            assert not out.exists()
            return
        upgrade.write(RELEASE, *files)
        script = out.read_text()
    # What the fragment is assumed to handle is warned of, a line each.
    assert err.getvalue().count("::warning::") == underived
    declared = (fragment or "").strip()
    wanted = [*drops, *body, declared]
    read = plain(script)
    assert all(plain(line) in read for line in wanted)
    unchanged = "-- No schema change between 1.0.0 and 1.1.0" in script
    assert unchanged == (not any(wanted))


# V: the floor block leads the previous schema, or is refused.
@given(
    st.data(),
    SLOTS,
    st.text().filter(lambda body: upgrade.FLOOR_TAG not in body),
    st.sampled_from(["lead", "tail", "candidate"]),
)
def test_the_floor_block_is_packaging(
    data: st.DataObject, drawn: tuple[Slot, ...], body: str, where: str
) -> None:
    """Dropped before the diff in its one place, never diffed elsewhere.

    Whatever it asks: each release's block is its own.
    """
    prev, new = pair(data, drawn)
    block = f"DO $pgrx_floor$\n{body}\n$pgrx_floor$;\n\n"
    if where == "lead":
        bare = upgrade.derive(prev, new, RELEASE)
        assert upgrade.derive(block + prev, new, RELEASE) == bare
        return
    # `;` first, so the block after it never leads.
    schemas = (f";\n{prev}{block}", new) if where == "tail" else (prev, block + new)
    with pytest.raises(findings.RefusedError, match="reserved"):
        upgrade.derive(*schemas, RELEASE)


# Every word and mark the reader looks for, to be put in any order.
MARKS = st.lists(
    st.sampled_from([
        *("CREATE FUNCTION f(", "CREATE TYPE (", "CREATE TABLE ;\n", ");\n"),
        *("CREATE ", "OR REPLACE ", "FUNCTION ", "TYPE ", "SCHEMA ", "TABLE "),
        *("GRANT ", "COMMENT ON ", "RETURNS ", " LANGUAGE ", " DEFAULT ", "DO "),
        *("(", ")", ",", ";", ";\n", "\n", " ", "foo", '"', "'", "é", "ﬁ"),
        *("[", "]", "E'", "U&", "\\", "=", "BEGIN ATOMIC ", "CASE ", "END"),
        *("$$", "$a$", "$pgrx_floor$", "--", "/*", "*/", "/", "\r", "\u2028"),
    ]),
    max_size=25,
).map("".join)
SCHEMA = MARKS | st.text()


# R: a text is derived or refused, and never ends in another exception.
@given(SCHEMA, SCHEMA)
@example("", "CREATE FUNCTION foo;\n")
@example("CREATE FUNCTION ;\n", "")
@example("", "CREATE FUNCTION f(a INT;\n")
@example("DO $a$ $b$;\n$a$;\n", "")
def test_any_two_texts_are_derived_or_refused(prev: str, new: str) -> None:
    """What is derived is statements, none empty."""
    with contextlib.suppress(findings.RefusedError):
        diff = upgrade.derive(prev, new, RELEASE)
        assert all([*diff.drops, *diff.body, *diff.failures])


# V: the tokens of a text, joined, are the text.
@given(SCHEMA)
def test_a_text_is_its_tokens_or_refused(text: str) -> None:
    """None is empty."""
    with contextlib.suppress(findings.RefusedError):
        read = [token.text for token in sql_tokens.tokens(text)]
        assert "".join(read) == text
        assert all(read)


# V: the guard's line is within the column rule, whatever the name.
@given(st.from_regex(r"[a-z][a-z0-9_]{0,40}", fullmatch=True))
def test_the_guard_fits_or_the_name_is_refused(ext: str) -> None:
    """One line of 80 columns at most, or a refusal with the name in it."""
    line = f"\\echo Use ALTER EXTENSION {ext} UPDATE to load this file. \\quit"
    release = upgrade.Release(ext, "1.0.0", "1.1.0")
    if len(line) <= 80:
        assert upgrade.render(release, upgrade.Diff(), "").startswith(f"{line}\n")
    else:
        with pytest.raises(findings.RefusedError, match=f"'{ext}'"):
            upgrade.render(release, upgrade.Diff(), "")


# R: nor do the files' bytes.
@given(st.binary(max_size=30), st.binary(max_size=30))
def test_any_bytes_are_read_or_refused(prev: bytes, new: bytes) -> None:
    """A script is written whole, or a refusal leaves none."""
    with (
        tempfile.TemporaryDirectory() as tmp,
        contextlib.redirect_stderr(io.StringIO()),
    ):
        root = Path(tmp)
        (root / "prev.sql").write_bytes(prev)
        (root / "new.sql").write_bytes(new)
        out = root / "upgrade.sql"
        try:
            upgrade.write(RELEASE, root / "prev.sql", root / "new.sql", out, None)
        except* findings.RefusedError:
            assert not out.exists()
        else:
            assert out.read_text().startswith("\\echo Use ALTER EXTENSION demo")
