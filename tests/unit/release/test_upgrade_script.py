r"""Table tests for the derived pgrx upgrade script (#772).

`belt generate-pgrx-upgrade` is mostly capability — download a tarball,
run a container, prove the result against a live Postgres. One part of
it is a pure function, and it is the part that decides what consumers
run: two generated schemas in, one upgrade script or one refusal out.
Every branch of it is reachable with two strings and no container.

WHAT DRIVES WHAT. The generator is belt/release/pgrx/upgrade_script.py,
whose `write` the derivation (`belt generate-pgrx-upgrade`) calls in
process; each row calls `write` the same way.

FIXTURES ARE REAL, then mutated where history offers nothing.
`testdata/lab_pg--0.27.0.sql` and `testdata/lab_pg--0.28.1.sql` are
`cargo pgrx package` output, extracted unedited from the published
`lab_pg-0.27.0-pg18-linux-amd64.tar.gz` and its 0.28.1 sibling on
release-lab, and `testdata/lab_pg--0.27.0--0.28.1.sql` is the upgrade
script the release path itself derived and shipped between them. So one
row here is a true oracle: real input, real expected output, byte for
byte.

The other rows mutate that capture, because the branches they exercise
have never happened in this organisation — lab_pg has carried the same
two functions since 0.14.2, and every published upgrade script it has is
a no-op. A mutation of a real capture still carries pgrx's own dialect
(`CREATE  FUNCTION` with two spaces, the `/* <begin connected objects>
*/` banners, the `-- src/lib.rs:6` provenance lines); only the delta is
mine. Inventing the dialect as well is what [[fixture-is-not-evidence]]
warns about, and burned canon v1.24.0.

THE GUARD IS THE OTHER HALF. #792 found that the emitted psql guard
exceeded the org's own 80-column SQL rule once the extension name was
long enough — invisible until then because `lab_pg` is six characters
and landed at 78. #794 fixed it by splitting the guard across three
lines; that shipped in canon v1.58.2 and was WRONG, because PostgreSQL's
extension loader ignores only lines BEGINNING WITH `\\echo`, so a bare
`\\quit` line is parsed and fails. #801 reverted to one shortened line.
The arithmetic is table-tested below. The half a linter cannot answer —
whether a database will actually load the file — is answered by a real
server, and not here: the generator's own proof stage
(release/pgrx/upgrade-proof.sh, run by `belt generate-pgrx-upgrade`)
installs the previous release, lands the derived script over it and
runs `ALTER EXTENSION UPDATE` on every Release PR, before any tag
exists. That stage is what refused the
three-line guard (#792, #801). Without a server, the rows below red on
that shape too: planting the v1.58.2 guard in the generator fails five
of them, the byte-for-byte reproduction among them (#1807).

"""

import itertools
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import pytest

from belt import findings, launcher
from belt.release.pgrx import upgrade_script
from belt.tree import RELEASE

# The recorded captures, beside the release rows (tests/release/testdata).
TESTDATA = Path(__file__).resolve().parents[2] / "release" / "testdata"

# The real capture, and the real thing the release path derived from it.
REAL_PREV = (TESTDATA / "lab_pg--0.27.0.sql").read_text()
REAL_NEW = (TESTDATA / "lab_pg--0.28.1.sql").read_text()
REAL_DERIVED = (TESTDATA / "lab_pg--0.27.0--0.28.1.sql").read_text()
# What every derived script opens with: the guard and the provenance,
# as the real one carries them.
HEADER = REAL_DERIVED.partition("-- No schema change")[0]

# The guard the loader tolerates: one line, `\quit` after an `\echo`.
GOOD_GUARD = "\\echo Use ALTER EXTENSION {ext} UPDATE to load this file. \\quit"
# The org's SQL column rule, named once so the rows below compare against
# it rather than against a literal nobody can grep for.
GUARD_COLUMNS = 80
# 58 fixed characters, so the longest name that fits is 22.
GUARD_FIXED = len(GOOD_GUARD.format(ext=""))
LONGEST_NAME_THAT_FITS = GUARD_COLUMNS - GUARD_FIXED


@dataclass(frozen=True)
class Derived:
    """What one derivation answered, and the script it wrote."""

    returncode: int
    stdout: str
    stderr: str
    script: str


class Derive(Protocol):
    """What the `derive` fixture hands a row."""

    def __call__(
        self,
        prev: str,
        new: str,
        *,
        ext: str = ...,
        versions: tuple[str, str] = ...,
        data: str | None = ...,
    ) -> Derived:
        """Run derive."""
        ...


@pytest.fixture
def derive(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> Derive:
    """Run one derivation of an upgrade script from two schema texts.

    Returns:
        A function that writes the schemas, calls `write` as the
        derivation does, and returns what it answered and the script it
        wrote: the empty string where it wrote none.

    """
    made = itertools.count()
    # The name the release step runs it under (#1934).
    monkeypatch.setattr(sys, "argv", ["generate-pgrx-upgrade"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")

    def run(
        prev: str,
        new: str,
        *,
        ext: str = "lab_pg",
        versions: tuple[str, str] = ("0.27.0", "0.28.1"),
        data: str | None = None,
    ) -> Derived:
        root = tmp_path / f"derivation{next(made)}"
        root.mkdir()
        (root / "prev.sql").write_text(prev)
        (root / "new.sql").write_text(new)
        fragment = None
        if data is not None:
            fragment = root / "next-data.sql"
            fragment.write_text(data)
        out = root / "upgrade.sql"
        status = launcher.ended(
            lambda: upgrade_script.write(
                upgrade_script.Release(ext, *versions),
                root / "prev.sql",
                root / "new.sql",
                out,
                fragment,
            )
        )
        script = out.read_text() if out.exists() else ""
        return Derived(status, *capfd.readouterr(), script)

    return run


# The line each refusal carries: the upgrade it leaves underived.
UNDERIVED = "  no upgrade script derived for lab_pg 0.27.0 -> 0.28.1\n"


def refused(*messages: str) -> Derived:
    """Name a refusal: these findings, each annotated, and no script.

    Returns:
        What the derivation answers.

    """
    lines = "".join(
        f"::error::generate-pgrx-upgrade: lab_pg: {m}\n{UNDERIVED}" for m in messages
    )
    return Derived(1, "", lines, "")


def stopped(message: str, underived: str = UNDERIVED) -> Derived:
    """Name a derivation stopped by one refusal, and no script.

    Returns:
        What the derivation answers.

    """
    return Derived(1, "", f"generate-pgrx-upgrade: {message}\n{underived}", "")


def written(*lines: str) -> Derived:
    """Name a script written: the header, then these lines.

    Returns:
        What the derivation answers.

    """
    return Derived(0, "", "", HEADER + "".join(f"{line}\n" for line in lines))


# The DDL deltas, named once. Kept out of the concatenations below
# because a SQL literal inside a `+` expression reads as query
# construction, and the org suppresses no rule anywhere.
PAIR_OF_INTS = "CREATE TYPE lab_pair AS (a INT, b INT);\n"
PAIR_WIDENED = "CREATE TYPE lab_pair AS (a INT, b TEXT);\n"
# pgrx declares a type's shell before its definition.
PAIR_SHELL = "CREATE TYPE lab_pair;\n"
WIDEN_MIGRATION = "ALTER TYPE lab_pair ALTER ATTRIBUTE b TYPE TEXT;"
SEED_ROW = "INSERT INTO lab_seed VALUES (1);\n"
ANSWER_COMMENT = "COMMENT ON FUNCTION lab_answer() IS 'the answer';\n"
# A statement longer than any message quotes.
LONG_ROW = f"ALTER TABLE lab_seed RENAME TO lab_{'x' * 250};\n"


def a_function(name: str, returns: str = "INT /* i32 */", args: str = "") -> str:
    """Return one pgrx-shaped function statement.

    pgrx's own spacing and banners, copied from the real capture: the
    double space after CREATE is what `FUNC_RE` has to tolerate, so a
    fixture that tidied it would stop testing the thing.

    Returns:
        A `/* <begin connected objects> */`-wrapped CREATE FUNCTION.

    """
    return (
        "/* <begin connected objects> */\n"
        f"-- crates/lab-pg/src/lib.rs:6\n"
        f"-- lab_pg::{name}\n"
        f'CREATE  FUNCTION "{name}"({args}) RETURNS {returns}\n'
        "STRICT\n"
        "LANGUAGE c /* Rust */\n"
        f"AS 'MODULE_PATHNAME', '{name}_wrapper';\n"
        "/* </end connected objects> */\n"
    )


def replaced(name: str, returns: str = "INT /* i32 */", args: str = "") -> str:
    """Spell `a_function`'s statement as the script creates it.

    Returns:
        Its CREATE OR REPLACE, as written over its lines.

    """
    return (
        f'CREATE OR REPLACE FUNCTION "{name}"({args}) RETURNS {returns}\n'
        "STRICT\n"
        "LANGUAGE c /* Rust */\n"
        f"AS 'MODULE_PATHNAME', '{name}_wrapper';"
    )


# The psql guard must fit 80 columns AND stay one line (#792, #801).
def test_the_real_derived_script_is_reproduced_byte_for_byte(derive: Derive) -> None:
    """The oracle row: real inputs, real published output.

    release-lab v0.28.1 shipped this exact file. If the generator
    stops producing it, something in the emission changed under a
    release path whose output is immutable once tagged.
    """
    assert derive(REAL_PREV, REAL_NEW) == Derived(0, "", "", REAL_DERIVED)


def test_the_guard_is_one_line_carrying_both_meta_commands(derive: Derive) -> None:
    r"""#801's invariant: only `\echo` lines are ignored by the loader.

    A bare `\\quit` on its own line is parsed by the server and
    fails. This is the shape assertion that v1.58.2 would not have
    survived.
    """
    script = derive(REAL_PREV, REAL_NEW).script
    first = script.splitlines()[0]
    assert first.startswith("\\echo "), first
    assert "\\quit" in first
    assert "\\quit" not in script.splitlines()[1:]


def test_every_emitted_line_fits_the_orgs_eighty_columns(derive: Derive) -> None:
    """The org's derived files meet the org's own rules (#792, ruled (a))."""
    script = derive(REAL_PREV, REAL_NEW).script
    too_long = [line for line in script.splitlines() if len(line) > GUARD_COLUMNS]
    assert list[str]() == too_long


def test_the_longest_name_that_fits_is_emitted_at_exactly_eighty(
    derive: Derive,
) -> None:
    """The ceiling is a measured boundary, not a rounded one."""
    name = "e" * LONGEST_NAME_THAT_FITS
    result = derive(REAL_PREV, REAL_NEW, ext=name)
    assert result.returncode == 0, result.stderr
    assert len(result.script.splitlines()[0]) == GUARD_COLUMNS


def test_one_character_more_refuses_with_the_arithmetic(derive: Derive) -> None:
    """A name a database would accept but the guard cannot carry.

    A PostgreSQL identifier may be 63 bytes, so this is a real
    ceiling. Failing here with the sum beats failing two minutes
    later in `lint:sql` with a column count.
    """
    name = "e" * (LONGEST_NAME_THAT_FITS + 1)
    assert derive(REAL_PREV, REAL_NEW, ext=name) == stopped(
        f"the psql guard would exceed 80 columns: {GUARD_FIXED} + len('{name}')"
        f" = {GUARD_COLUMNS + 1} > {GUARD_COLUMNS}. The guard must stay one line"
        " (only \\echo lines are ignored by the extension loader), so shorten"
        " the extension name or re-shape the guard in this script.",
        UNDERIVED.replace("lab_pg", name),
    )


def test_an_underivable_change_raises_one_refusal_each() -> None:
    """Two changes are a group of two, each naming the upgrade left underived."""
    release = upgrade_script.Release("lab_pg", "0.27.0", "0.28.1")
    diff = upgrade_script.Diff(failures=["first", "second"])
    with pytest.RaisesGroup(findings.RefusedError, findings.RefusedError) as raised:
        upgrade_script.accept(diff, release, declared=False)
    underived = ("no upgrade script derived for lab_pg 0.27.0 -> 0.28.1",)
    assert [
        (str(e), e.detail, e.subject, e.status, e.annotate)
        for e in raised.value.exceptions
        if isinstance(e, findings.RefusedError)  # the group holds no nested group
    ] == [
        ("first", underived, "lab_pg", 1, True),
        ("second", underived, "lab_pg", 1, True),
    ]


def test_a_name_the_guard_cannot_carry_raises_its_refusal() -> None:
    """The guard raises the refusal with its arithmetic, status 1, no file."""
    name = "e" * (LONGEST_NAME_THAT_FITS + 1)
    with pytest.raises(findings.RefusedError) as refused:
        upgrade_script.guard(name)
    error = refused.value
    assert (str(error), error.subject, error.status, error.annotate) == (
        (
            f"the psql guard would exceed 80 columns: {GUARD_FIXED} + len('{name}')"
            f" = {GUARD_COLUMNS + 1} > {GUARD_COLUMNS}. The guard must stay one line"
            " (only \\echo lines are ignored by the extension loader), so shorten"
            " the extension name or re-shape the guard in this script."
        ),
        "",
        1,
        False,
    )


# What the diff of two generated schemas is allowed to become.
#
# Four classes, each with its own rule: functions are replaceable,
# named objects are creatable and droppable but not changeable,
# COMMENT/GRANT/REVOKE are always replayable, and everything else is
# opaque — fine while identical, underivable otherwise.
def test_identical_schemas_derive_a_library_only_release(derive: Derive) -> None:
    """No DDL at all is a valid answer, and says which release it was."""
    assert derive(REAL_PREV, REAL_PREV) == written(
        "-- No schema change between 0.27.0 and 0.28.1: this",
        "-- release alters only the compiled library.",
    )


def test_a_new_function_is_created_replaceably(derive: Derive) -> None:
    """CREATE OR REPLACE, so a re-run over a partial upgrade is safe.

    An unchanged function is not emitted: the previous install
    already ran it.
    """
    assert derive(REAL_PREV, REAL_PREV + a_function("lab_extra")) == written(
        replaced("lab_extra")
    )


def test_a_removed_function_is_dropped_by_signature(derive: Derive) -> None:
    """DROP FUNCTION names the identity arguments, never the defaults.

    A comma inside a default's own parentheses does not split an
    argument.
    """
    args = "a INT DEFAULT lab_f(lab_g(1), 2), b TEXT"
    assert derive(REAL_PREV + a_function("lab_extra", args=args), REAL_PREV) == (
        written('DROP FUNCTION "lab_extra"(a INT, b TEXT);')
    )


def test_a_changed_return_type_is_dropped_before_it_is_recreated(
    derive: Derive,
) -> None:
    """CREATE OR REPLACE cannot change a return type; Postgres refuses it.

    The arguments are read to their own closing parenthesis, past a
    type's.
    """
    args = "a NUMERIC(10, 2)"
    assert derive(
        REAL_PREV + a_function("lab_extra", returns="INT /* i32 */", args=args),
        REAL_PREV + a_function("lab_extra", returns="TEXT /* String */", args=args),
    ) == written(
        'DROP FUNCTION "lab_extra"(a NUMERIC(10, 2));',
        replaced("lab_extra", returns="TEXT /* String */", args=args),
    )


def test_a_changed_default_is_replaced_in_place(derive: Derive) -> None:
    """Only a change between the arguments and LANGUAGE drops the function."""
    assert derive(
        REAL_PREV + a_function("lab_extra", args="a INT DEFAULT 1"),
        REAL_PREV + a_function("lab_extra", args="a INT DEFAULT 2"),
    ) == written(replaced("lab_extra", args="a INT DEFAULT 2"))


def test_the_return_type_is_read_whole_after_the_arguments(derive: Derive) -> None:
    """`)RETURNS` and `) RETURNS` return the same type: no drop."""
    unspaced = a_function("lab_extra").replace(") RETURNS", ")RETURNS")
    assert derive(REAL_PREV + a_function("lab_extra"), REAL_PREV + unspaced) == (
        written(replaced("lab_extra").replace(") RETURNS", ")RETURNS"))
    )


def test_a_quoted_name_may_hold_a_parenthesis(derive: Derive) -> None:
    """The arguments open at the first `(`, after the name."""
    assert derive(REAL_PREV + a_function("lab)x", args="a INT"), REAL_PREV) == (
        written('DROP FUNCTION "lab)x"(a INT);')
    )


def test_an_unclosed_argument_list_is_refused_by_name(derive: Derive) -> None:
    """A function whose arguments never close is not guessed at."""
    rest = f'"lab_extra"({"a INT, " * 40}z INT RETURNS INT'
    unclosed = f"CREATE FUNCTION {rest};\n"
    assert derive(REAL_PREV, REAL_PREV + unclosed) == stopped(
        f"unbalanced parentheses in: {rest[:200]!r}"
    )


def test_drops_come_out_in_reverse_creation_order(derive: Derive) -> None:
    """The closest thing to a correct destroy order two schemas offer."""
    removed = a_function("lab_first") + a_function("lab_second")
    assert derive(REAL_PREV + removed, REAL_PREV) == written(
        'DROP FUNCTION "lab_second"();',
        'DROP FUNCTION "lab_first"();',
    )


def test_a_new_named_object_is_created_and_a_removed_one_dropped(
    derive: Derive,
) -> None:
    """Named kinds are creatable when new and droppable when gone.

    A type pgrx declares twice, its shell then its definition, is
    dropped once.
    """
    typ = PAIR_SHELL + PAIR_OF_INTS
    assert derive(REAL_PREV, REAL_PREV + typ) == written(
        "CREATE TYPE lab_pair;", "CREATE TYPE lab_pair AS (a INT, b INT);"
    )
    assert derive(REAL_PREV + typ, REAL_PREV) == written("DROP TYPE lab_pair;")


def test_drops_and_creates_are_two_paragraphs(derive: Derive) -> None:
    """A blank line between them, and only where there are both."""
    assert derive(
        REAL_PREV + PAIR_OF_INTS, REAL_PREV + a_function("lab_extra")
    ) == written("DROP TYPE lab_pair;", "", replaced("lab_extra"))


def test_a_changed_named_object_refuses_and_names_the_remedy(derive: Derive) -> None:
    """An in-place change to a TYPE is not derivable from two schemas."""
    assert derive(REAL_PREV + PAIR_OF_INTS, REAL_PREV + PAIR_WIDENED) == refused(
        "TYPE lab_pair changed since 0.27.0; in-place changes to this kind are"
        " not derivable — provide the migration in sql/next-data.sql"
    )


def test_a_name_is_read_to_its_last_letter(derive: Derive) -> None:
    """Only the statement's `;` is dropped, whatever its name ends in."""
    assert derive(REAL_PREV, f"{REAL_PREV}CREATE SCHEMA X;\n") == written(
        "CREATE SCHEMA X;"
    )


def test_a_named_object_without_a_name_is_refused(derive: Derive) -> None:
    """The name is read, never guessed: the statement is quoted to 200."""
    nameless = f"CREATE TYPE (a INT{', b INT' * 40});\n"
    statement = nameless.removesuffix(";\n")
    assert derive(REAL_PREV, REAL_PREV + nameless) == stopped(
        f"cannot name TYPE in: {statement[:200]!r}"
    )


def test_a_new_opaque_statement_refuses(derive: Derive) -> None:
    """Anything the generator cannot classify must not be guessed at.

    Each is named, quoted to 160 characters.
    """
    assert derive(REAL_PREV, REAL_PREV + SEED_ROW + LONG_ROW) == refused(
        "statement new since 0.27.0 and not derivable:"
        " 'INSERT INTO lab_seed VALUES (1)'",
        "statement new since 0.27.0 and not derivable:"
        f" {LONG_ROW.removesuffix(';\n')[:160]!r}",
    )


def test_a_removed_opaque_statement_refuses(derive: Derive) -> None:
    """Both directions: a disappearing opaque statement is not a drop.

    Quoted normalised, to 160 characters: no comment, one space for
    each run of white space, no `;`.
    """
    row = "INSERT INTO lab_seed\n-- the seed\n  /* one */ VALUES (1);\n"
    assert derive(REAL_PREV + row + LONG_ROW, REAL_PREV) == refused(
        "statement removed since 0.27.0 and not derivable:"
        " 'INSERT INTO lab_seed VALUES (1)'",
        "statement removed since 0.27.0 and not derivable:"
        f" {LONG_ROW.removesuffix(';\n')[:160]!r}",
    )


def test_an_unchanged_opaque_statement_is_fine_and_silent(derive: Derive) -> None:
    """It is already in the installed extension; replaying it is not owed.

    What follows it is still derived.
    """
    opaque = SEED_ROW
    assert derive(
        REAL_PREV + opaque, REAL_PREV + opaque + a_function("lab_extra")
    ) == written(replaced("lab_extra"))


def test_a_new_comment_is_replayed(derive: Derive) -> None:
    """COMMENT/GRANT/REVOKE are always safe to re-apply."""
    assert derive(REAL_PREV, REAL_PREV + ANSWER_COMMENT) == written(
        "COMMENT ON FUNCTION lab_answer() IS 'the answer';"
    )


def test_a_new_grant_beside_an_unchanged_comment_is_replayed(derive: Derive) -> None:
    """Each statement is its own key: an unchanged one hides no new one."""
    grant = "GRANT USAGE ON SCHEMA public TO lab;\n"
    assert derive(
        REAL_PREV + ANSWER_COMMENT, REAL_PREV + ANSWER_COMMENT + grant
    ) == written(grant.removesuffix("\n"))


def test_an_unchanged_comment_is_not_replayed(derive: Derive) -> None:
    """Replayable is not the same as replayed: identical means nothing to do."""
    comment = ANSWER_COMMENT
    assert derive(REAL_PREV + comment, REAL_PREV + comment) == written(
        "-- No schema change between 0.27.0 and 0.28.1: this",
        "-- release alters only the compiled library.",
    )


def test_a_data_fragment_downgrades_refusals_and_is_folded_in(
    derive: Derive,
) -> None:
    """`sql/next-data.sql` is the author declaring they handled it.

    The declaration is not trusted — the round-trip proof still
    compares catalogs — but it must stop the generator refusing, and
    the fragment must reach the emitted script.
    """
    result = derive(
        REAL_PREV + PAIR_OF_INTS,
        REAL_PREV + PAIR_WIDENED,
        data=f"\n{WIDEN_MIGRATION}\n\n",
    )
    assert result == Derived(
        0,
        "",
        "::warning::lab_pg: TYPE lab_pair changed since 0.27.0; in-place changes"
        " to this kind are not derivable — provide the migration in"
        " sql/next-data.sql — assuming sql/next-data.sql handles it; the"
        " round-trip proof decides\n",
        written(
            "",
            "-- Authored data migration for this cycle (sql/next-data.sql):",
            WIDEN_MIGRATION,
        ).script,
    )


def test_a_fragment_follows_what_was_derived(derive: Derive) -> None:
    """The derived change first, then the author's, a blank line between."""
    assert derive(
        REAL_PREV, REAL_PREV + ANSWER_COMMENT, data=WIDEN_MIGRATION
    ) == written(
        "COMMENT ON FUNCTION lab_answer() IS 'the answer';",
        "",
        "-- Authored data migration for this cycle (sql/next-data.sql):",
        WIDEN_MIGRATION,
    )


# How the schemas are read into statements.
@pytest.mark.parametrize(
    "body",
    [
        (
            'CREATE  FUNCTION "lab_plpgsql"() RETURNS INT\n'
            "LANGUAGE plpgsql AS $body$\n"
            "BEGIN\n"
            "  PERFORM $x$ a; $x$;\n"
            "  RETURN 1;\n"
            "END\n"
            "$body$;  \n"
        ),
        (
            'CREATE  FUNCTION "lab_sql"() RETURNS INT\n'
            "LANGUAGE sql AS $$\n"
            "SELECT 1;\n"
            "$$;\n"
        ),
    ],
    ids=["tagged", "bare"],
)
def test_a_dollar_quoted_body_is_one_statement(derive: Derive, body: str) -> None:
    """A `;` inside the quotes ends no statement, under any tag.

    Only the tag that opened the quote closes it. A line's trailing
    white space after its `;` still ends one.
    """
    assert derive(REAL_PREV, REAL_PREV + body) == written(
        body.replace("CREATE  FUNCTION", "CREATE OR REPLACE FUNCTION").rstrip()
    )


def test_leading_comments_are_not_the_statement(derive: Derive) -> None:
    """Line and block comments before a statement, indented or not, go."""
    commented = (
        "-- one\n"
        "   -- two, indented\n"
        "/* a banner */CREATE TYPE lab_pair;\n"
        "-- a schema may end on a comment"
    )
    assert derive(REAL_PREV, REAL_PREV + commented) == written("CREATE TYPE lab_pair;")


def test_an_unterminated_statement_fails_rather_than_truncating(
    derive: Derive,
) -> None:
    """A schema the splitter cannot finish reading is not a smaller schema.

    The message quotes its first line, to 200 characters.
    """
    first = LONG_ROW.removesuffix(";\n")
    assert derive(REAL_PREV, f"{first}\n-- unended\n") == stopped(
        f"unterminated statement in generated schema: {first[:200]!r}"
    )


@pytest.mark.parametrize("comment", ["/*/ a banner */", "/**/"], ids=["slash", "empty"])
def test_a_block_comment_does_not_close_on_its_own_opener(
    derive: Derive, comment: str
) -> None:
    """`/*/` opens a comment and `/**/` closes one: `*/` is read after `/*`."""
    commented = f"{comment}CREATE TYPE lab_pair;\n"
    assert derive(REAL_PREV, REAL_PREV + commented) == written("CREATE TYPE lab_pair;")


def test_an_unterminated_block_comment_fails_by_name(derive: Derive) -> None:
    """A comment that never closes hides no statement: quoted to 200."""
    comment = f"/* {'x' * 250};\n"
    assert derive(REAL_PREV, REAL_PREV + comment) == stopped(
        f"unterminated block comment: {comment.strip()[:200]!r}"
    )


FLOOR_SQL = RELEASE / "pgrx" / "floor.sql.in"


def floor_block(version: str = "0.27.0") -> str:
    """Return the floor block exactly as the build prepends it (#1274).

    The template is the build's own release/pgrx/floor.sql.in (#1380),
    read as floor.sh reads it and filled the way it fills it, followed
    by the blank line the build leaves before the generated schema.

    Returns:
        The block that heads a published `lab_pg--<version>.sql`.

    """
    block = FLOOR_SQL.read_text().rstrip("\n")
    for field, value in (
        ("@NUM@", "180007"),
        ("@XY@", "18.7"),
        ("@EXT@", "lab_pg"),
        ("@VERSION@", version),
    ):
        block = block.replace(field, value)
    return block + "\n\n"


PREV_REFUSED = (
    "generate-pgrx-upgrade: previous schema lab_pg--0.27.0.sql uses the reserved"
    " $pgrx_floor$ tag other than as its one leading floor block\n"
    f"{UNDERIVED}"
)
NEW_REFUSED = (
    "generate-pgrx-upgrade: candidate schema lab_pg--0.28.1.sql carries the reserved"
    " $pgrx_floor$ tag; the floor block is packaging, never schema\n"
    f"{UNDERIVED}"
)
BLOCK = floor_block()
THE_TAG_ANYWHERE_ELSE_IS_REFUSED_BY_NAME_ROWS = [
    ("after the generated schema", REAL_PREV + "\n" + BLOCK, REAL_NEW),
    ("two leading blocks", BLOCK + BLOCK + REAL_PREV, REAL_NEW),
    (
        "after a leading comment",
        "-- a comment\n" + BLOCK + REAL_PREV,
        REAL_NEW,
    ),
    (
        "a function body quoted with the tag",
        REAL_PREV + "SELECT $pgrx_floor$ x $pgrx_floor$;\n",
        REAL_NEW,
    ),
]
A_CANDIDATE_CARRYING_THE_BLOCK_IS_REFUSED_NOT_DIFFED_ROWS = [
    ("leading", REAL_PREV, floor_block("0.28.1") + REAL_NEW),
    ("both sides", floor_block() + REAL_PREV, floor_block("0.28.1") + REAL_NEW),
]


# The floor block is packaging, not schema (#1274).
#
# A previous release's shipped schema begins with it; the candidate,
# a package build, never does. Dropped from the previous schema as its
# one leading statement, refused anywhere else, in either schema.
def test_a_leading_block_derives_what_the_bare_pair_derives(derive: Derive) -> None:
    """The block changes nothing: the real oracle pair, and a delta."""
    for new in (REAL_NEW, REAL_NEW + a_function("lab_extra")):
        bare = derive(REAL_PREV, new)
        assert bare.returncode == 0, bare.stderr
        assert derive(floor_block() + REAL_PREV, new) == bare


@pytest.mark.parametrize(
    ("prev", "new"),
    [
        pytest.param(prev, new, id=name)
        for name, prev, new in THE_TAG_ANYWHERE_ELSE_IS_REFUSED_BY_NAME_ROWS
    ],
)
def test_the_tag_anywhere_else_is_refused_by_name(
    prev: str, new: str, derive: Derive
) -> None:
    """A block that is not the one leading statement is never stripped."""
    assert derive(prev, new) == Derived(1, "", PREV_REFUSED, "")


@pytest.mark.parametrize(
    ("prev", "new"),
    [
        pytest.param(prev, new, id=name)
        for name, prev, new in A_CANDIDATE_CARRYING_THE_BLOCK_IS_REFUSED_NOT_DIFFED_ROWS
    ],
)
def test_a_candidate_carrying_the_block_is_refused_not_diffed(
    prev: str, new: str, derive: Derive
) -> None:
    """The candidate is a package build; the block there is a defect."""
    assert derive(prev, new) == Derived(1, "", NEW_REFUSED, "")
