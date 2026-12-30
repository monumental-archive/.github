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
from typing import TYPE_CHECKING, NamedTuple, Protocol

import pytest

from belt import findings, launcher
from belt.release.pgrx import upgrade_script
from belt.tree import RELEASE

if TYPE_CHECKING:
    from collections.abc import Callable

# The recorded captures, beside the release rows (tests/testdata/release).
TESTDATA = Path(__file__).resolve().parents[2] / "testdata" / "release"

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


class Real(NamedTuple):
    """The real capture, and the real thing the release path derived from it."""

    prev: str
    new: str
    derived: str

    def written(self, *lines: str) -> Derived:
        """Name a script written: the real header, then these lines.

        The header is what every derived script opens with: the guard
        and the provenance, as the real one carries them.

        Returns:
            What the derivation answers.

        """
        header = self.derived.partition("-- No schema change")[0]
        return Derived(0, "", "", header + "".join(f"{line}\n" for line in lines))


@pytest.fixture(scope="module")
def real() -> Real:
    """Read the recorded captures, beside the release rows.

    Returns:
        lab_pg 0.27.0's schema, 0.28.1's, and the script derived between.

    """
    return Real(
        (TESTDATA / "lab_pg--0.27.0.sql").read_text(),
        (TESTDATA / "lab_pg--0.28.1.sql").read_text(),
        (TESTDATA / "lab_pg--0.27.0--0.28.1.sql").read_text(),
    )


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
    double space after CREATE is what the reader has to tolerate, so a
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
def test_the_real_derived_script_is_reproduced_byte_for_byte(
    derive: Derive, real: Real
) -> None:
    """The oracle row: real inputs, real published output.

    release-lab v0.28.1 shipped this exact file. If the generator
    stops producing it, something in the emission changed under a
    release path whose output is immutable once tagged.
    """
    assert derive(real.prev, real.new) == Derived(0, "", "", real.derived)


def test_the_guard_is_one_line_carrying_both_meta_commands(
    derive: Derive, real: Real
) -> None:
    r"""#801's invariant: only `\echo` lines are ignored by the loader.

    A bare `\\quit` on its own line is parsed by the server and
    fails. This is the shape assertion that v1.58.2 would not have
    survived.
    """
    script = derive(real.prev, real.new).script
    first = script.splitlines()[0]
    assert first.startswith("\\echo "), first
    assert "\\quit" in first
    assert "\\quit" not in script.splitlines()[1:]


def test_every_emitted_line_fits_the_orgs_eighty_columns(
    derive: Derive, real: Real
) -> None:
    """The org's derived files meet the org's own rules (#792, ruled (a))."""
    script = derive(real.prev, real.new).script
    too_long = [line for line in script.splitlines() if len(line) > GUARD_COLUMNS]
    assert too_long == []


def test_the_longest_name_that_fits_is_emitted_at_exactly_eighty(
    derive: Derive,
    real: Real,
) -> None:
    """The ceiling is a measured boundary, not a rounded one."""
    name = "e" * LONGEST_NAME_THAT_FITS
    result = derive(real.prev, real.new, ext=name)
    assert result.returncode == 0, result.stderr
    assert len(result.script.splitlines()[0]) == GUARD_COLUMNS


def test_one_character_more_refuses_with_the_arithmetic(
    derive: Derive, real: Real
) -> None:
    """A name a database would accept but the guard cannot carry.

    A PostgreSQL identifier may be 63 bytes, so this is a real
    ceiling. Failing here with the sum beats failing two minutes
    later in `lint:sql` with a column count.
    """
    name = "e" * (LONGEST_NAME_THAT_FITS + 1)
    assert derive(real.prev, real.new, ext=name) == stopped(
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
    assert raised.value.message == "changes the generator cannot derive"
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
def test_identical_schemas_derive_a_library_only_release(
    derive: Derive, real: Real
) -> None:
    """No DDL at all is a valid answer, and says which release it was."""
    assert derive(real.prev, real.prev) == real.written(
        "-- No schema change between 0.27.0 and 0.28.1: this",
        "-- release alters only the compiled library.",
    )


def test_a_new_function_is_created_replaceably(derive: Derive, real: Real) -> None:
    """CREATE OR REPLACE, so a re-run over a partial upgrade is safe.

    An unchanged function is not emitted: the previous install
    already ran it.
    """
    assert derive(real.prev, real.prev + a_function("lab_extra")) == real.written(
        replaced("lab_extra")
    )


def test_a_removed_function_is_dropped_by_signature(derive: Derive, real: Real) -> None:
    """DROP FUNCTION names the identity arguments, never the defaults.

    A comma inside a default's own parentheses does not split an
    argument.
    """
    args = "a INT DEFAULT lab_f(lab_g(1), 2), b TEXT"
    assert derive(real.prev + a_function("lab_extra", args=args), real.prev) == (
        real.written('DROP FUNCTION "lab_extra"(a INT, b TEXT);')
    )


def test_a_changed_return_type_is_dropped_before_it_is_recreated(
    derive: Derive,
    real: Real,
) -> None:
    """CREATE OR REPLACE cannot change a return type; Postgres refuses it.

    The arguments are read to their own closing parenthesis, past a
    type's.
    """
    args = "a NUMERIC(10, 2)"
    assert derive(
        real.prev + a_function("lab_extra", returns="INT /* i32 */", args=args),
        real.prev + a_function("lab_extra", returns="TEXT /* String */", args=args),
    ) == real.written(
        'DROP FUNCTION "lab_extra"(a NUMERIC(10, 2));',
        replaced("lab_extra", returns="TEXT /* String */", args=args),
    )


def test_a_changed_default_is_replaced_in_place(derive: Derive, real: Real) -> None:
    """Only a change between the arguments and LANGUAGE drops the function."""
    assert derive(
        real.prev + a_function("lab_extra", args="a INT DEFAULT 1"),
        real.prev + a_function("lab_extra", args="a INT DEFAULT 2"),
    ) == real.written(replaced("lab_extra", args="a INT DEFAULT 2"))


def test_a_changed_body_is_replaced_in_place(derive: Derive, real: Real) -> None:
    """What follows LANGUAGE is not the return type: no drop."""
    was = a_function("lab_extra")
    now = was.replace("lab_extra_wrapper", "lab_other_wrapper")
    assert derive(real.prev + was, real.prev + now) == real.written(
        replaced("lab_extra").replace("lab_extra_wrapper", "lab_other_wrapper")
    )


def test_the_return_type_is_read_whole_after_the_arguments(
    derive: Derive, real: Real
) -> None:
    """`)RETURNS` and `) RETURNS` return the same type: no drop."""
    unspaced = a_function("lab_extra").replace(") RETURNS", ")RETURNS")
    assert derive(real.prev + a_function("lab_extra"), real.prev + unspaced) == (
        real.written(replaced("lab_extra").replace(") RETURNS", ")RETURNS"))
    )


def test_a_quoted_name_may_hold_a_parenthesis(derive: Derive, real: Real) -> None:
    """The arguments open at the first `(`, after the name."""
    assert derive(real.prev + a_function("lab)x", args="a INT"), real.prev) == (
        real.written('DROP FUNCTION "lab)x"(a INT);')
    )


def test_an_unclosed_argument_list_is_refused_by_name(
    derive: Derive, real: Real
) -> None:
    """A function whose arguments never close is not guessed at.

    No `;` in an open bracket ends a statement.
    """
    rest = f'"lab_extra"({"a INT, " * 40}z INT RETURNS INT'
    unclosed = f"CREATE FUNCTION {rest};"
    assert derive(real.prev, f"{real.prev}{unclosed}\n") == stopped(
        f"unterminated statement in generated schema: {unclosed[:200]!r}"
    )


def test_a_function_without_an_argument_list_is_refused_by_name(
    derive: Derive, real: Real
) -> None:
    """No `(` anywhere: refused in the generator's words, quoted to 200 (#3656)."""
    assert derive(real.prev, f"{real.prev}CREATE FUNCTION foo;\n") == stopped(
        "no argument list in: 'CREATE FUNCTION foo'"
    )
    bare = f"CREATE FUNCTION {'x' * 250}"
    assert derive(f"{bare};\n", real.new) == stopped(
        f"no argument list in: {bare[:200]!r}"
    )


def test_drops_come_out_in_reverse_creation_order(derive: Derive, real: Real) -> None:
    """The closest thing to a correct destroy order two schemas offer."""
    removed = a_function("lab_first") + a_function("lab_second")
    assert derive(real.prev + removed, real.prev) == real.written(
        'DROP FUNCTION "lab_second"();',
        'DROP FUNCTION "lab_first"();',
    )


def test_a_new_named_object_is_created_and_a_removed_one_dropped(
    derive: Derive,
    real: Real,
) -> None:
    """Named kinds are creatable when new and droppable when gone.

    A type pgrx declares twice, its shell then its definition, is
    dropped once.
    """
    typ = PAIR_SHELL + PAIR_OF_INTS
    assert derive(real.prev, real.prev + typ) == real.written(
        "CREATE TYPE lab_pair;", "CREATE TYPE lab_pair AS (a INT, b INT);"
    )
    assert derive(real.prev + typ, real.prev) == real.written("DROP TYPE lab_pair;")


def test_drops_and_creates_are_two_paragraphs(derive: Derive, real: Real) -> None:
    """A blank line between them, and only where there are both."""
    assert derive(
        real.prev + PAIR_OF_INTS, real.prev + a_function("lab_extra")
    ) == real.written("DROP TYPE lab_pair;", "", replaced("lab_extra"))


def test_a_changed_named_object_refuses_and_names_the_remedy(
    derive: Derive, real: Real
) -> None:
    """An in-place change to a TYPE is not derivable from two schemas."""
    assert derive(real.prev + PAIR_OF_INTS, real.prev + PAIR_WIDENED) == refused(
        "TYPE lab_pair changed since 0.27.0; in-place changes to this kind are"
        " not derivable — provide the migration in sql/next-data.sql"
    )


def test_a_name_is_read_to_its_last_letter(derive: Derive, real: Real) -> None:
    """Only the statement's `;` is dropped, whatever its name ends in."""
    assert derive(real.prev, f"{real.prev}CREATE SCHEMA X;\n") == real.written(
        "CREATE SCHEMA X;"
    )


def test_a_named_object_without_a_name_is_refused(derive: Derive, real: Real) -> None:
    """The name is read, never guessed: the statement is quoted to 200."""
    nameless = f"CREATE TYPE (a INT{', b INT' * 40});\n"
    statement = nameless.removesuffix(";\n")
    assert derive(real.prev, real.prev + nameless) == stopped(
        f"cannot name TYPE in: {statement[:200]!r}"
    )


def test_a_new_opaque_statement_refuses(derive: Derive, real: Real) -> None:
    """Anything the generator cannot classify must not be guessed at.

    Each is named, quoted to 160 characters.
    """
    assert derive(real.prev, real.prev + SEED_ROW + LONG_ROW) == refused(
        "statement new since 0.27.0 and not derivable:"
        " 'INSERT INTO lab_seed VALUES (1)'",
        "statement new since 0.27.0 and not derivable:"
        f" {LONG_ROW.removesuffix(';\n')[:160]!r}",
    )


def test_a_removed_opaque_statement_refuses(derive: Derive, real: Real) -> None:
    """Both directions: a disappearing opaque statement is not a drop.

    Quoted normalised, to 160 characters: no comment, one space for
    each run of white space, no `;`.
    """
    row = "INSERT INTO lab_seed\n-- the seed\n  /* one */ VALUES (1);\n"
    assert derive(real.prev + row + LONG_ROW, real.prev) == refused(
        "statement removed since 0.27.0 and not derivable:"
        " 'INSERT INTO lab_seed VALUES (1)'",
        "statement removed since 0.27.0 and not derivable:"
        f" {LONG_ROW.removesuffix(';\n')[:160]!r}",
    )


def test_an_unchanged_opaque_statement_is_fine_and_silent(
    derive: Derive, real: Real
) -> None:
    """It is already in the installed extension; replaying it is not owed.

    What follows it is still derived.
    """
    opaque = SEED_ROW
    assert derive(
        real.prev + opaque, real.prev + opaque + a_function("lab_extra")
    ) == real.written(replaced("lab_extra"))


def test_a_new_comment_is_replayed(derive: Derive, real: Real) -> None:
    """COMMENT/GRANT/REVOKE are always safe to re-apply."""
    assert derive(real.prev, real.prev + ANSWER_COMMENT) == real.written(
        "COMMENT ON FUNCTION lab_answer() IS 'the answer';"
    )


def test_a_new_grant_beside_an_unchanged_comment_is_replayed(
    derive: Derive, real: Real
) -> None:
    """Each statement is its own key: an unchanged one hides no new one."""
    grant = "GRANT USAGE ON SCHEMA public TO lab;\n"
    assert derive(
        real.prev + ANSWER_COMMENT, real.prev + ANSWER_COMMENT + grant
    ) == real.written(grant.removesuffix("\n"))


def test_an_unchanged_comment_is_not_replayed(derive: Derive, real: Real) -> None:
    """Replayable is not the same as replayed: identical means nothing to do."""
    comment = ANSWER_COMMENT
    assert derive(real.prev + comment, real.prev + comment) == real.written(
        "-- No schema change between 0.27.0 and 0.28.1: this",
        "-- release alters only the compiled library.",
    )


def test_a_data_fragment_downgrades_refusals_and_is_folded_in(
    derive: Derive,
    real: Real,
) -> None:
    """`sql/next-data.sql` is the author declaring they handled it.

    The declaration is not trusted — the round-trip proof still
    compares catalogs — but it must stop the generator refusing, and
    the fragment must reach the emitted script.
    """
    result = derive(
        real.prev + PAIR_OF_INTS,
        real.prev + PAIR_WIDENED,
        data=f"\n{WIDEN_MIGRATION}\n\n",
    )
    assert result == Derived(
        0,
        "",
        "::warning::lab_pg: TYPE lab_pair changed since 0.27.0; in-place changes"
        " to this kind are not derivable — provide the migration in"
        " sql/next-data.sql — assuming sql/next-data.sql handles it; the"
        " round-trip proof decides\n",
        real.written(
            "",
            "-- Authored data migration for this cycle (sql/next-data.sql):",
            WIDEN_MIGRATION,
        ).script,
    )


def test_a_fragment_follows_what_was_derived(derive: Derive, real: Real) -> None:
    """The derived change first, then the author's, a blank line between."""
    assert derive(
        real.prev, real.prev + ANSWER_COMMENT, data=WIDEN_MIGRATION
    ) == real.written(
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
def test_a_dollar_quoted_body_is_one_statement(
    derive: Derive, body: str, real: Real
) -> None:
    """A `;` inside the quotes ends no statement, under any tag.

    Only the tag that opened the quote closes it. A line's trailing
    white space after its `;` still ends one.
    """
    assert derive(real.prev, real.prev + body) == real.written(
        body.replace("CREATE  FUNCTION", "CREATE OR REPLACE FUNCTION").rstrip()
    )


def test_leading_comments_are_not_the_statement(derive: Derive, real: Real) -> None:
    """Line and block comments before a statement, indented or not, go."""
    commented = (
        "-- one\n"
        "   -- two, indented\n"
        "/* a banner */CREATE TYPE lab_pair;\n"
        "-- a schema may end on a comment"
    )
    assert derive(real.prev, real.prev + commented) == real.written(
        "CREATE TYPE lab_pair;"
    )


def test_an_unterminated_statement_fails_rather_than_truncating(
    derive: Derive,
    real: Real,
) -> None:
    """A schema the splitter cannot finish reading is not a smaller schema.

    The message quotes it from its first word, to 200 characters.
    """
    first = LONG_ROW.removesuffix(";\n")
    assert derive(real.prev, f"{first}\n-- unended\n") == stopped(
        f"unterminated statement in generated schema: {first[:200]!r}"
    )


@pytest.mark.parametrize("comment", ["/*/ a banner */", "/**/"], ids=["slash", "empty"])
def test_a_block_comment_does_not_close_on_its_own_opener(
    derive: Derive,
    comment: str,
    real: Real,
) -> None:
    """`/*/` opens a comment and `/**/` closes one: `*/` is read after `/*`."""
    commented = f"{comment}CREATE TYPE lab_pair;\n"
    assert derive(real.prev, real.prev + commented) == real.written(
        "CREATE TYPE lab_pair;"
    )


def test_an_unterminated_block_comment_fails_by_name(
    derive: Derive, real: Real
) -> None:
    """A comment that never closes hides no statement: quoted to 200."""
    comment = f"/* {'x' * 250};\n"
    line = real.prev.count("\n") + 1
    assert derive(real.prev, real.prev + comment) == stopped(
        f"/* opened at line {line} is never closed: {comment[:200]!r}"
    )


def test_a_refusal_counts_its_lines_from_the_files_first(
    derive: Derive, real: Real
) -> None:
    """The floor block a previous schema opens with is counted (#3706)."""
    head = floor_block()
    assert derive(f"{head}SELECT 'a;\n", real.new) == stopped(
        f"' opened at line {head.count('\n') + 1} is never closed: \"'a;\\n\""
    )


# What a quote holds is never read as SQL (#3706).
def test_a_default_with_a_comma_or_a_bracket_drops_by_its_types(
    derive: Derive,
) -> None:
    """A comma in a literal or in `[]` splits no argument.

    An argument's type ends at `DEFAULT` or at `=`, in any case, and a
    quoted name spelled like either is a name.
    """
    for args, dropped in (
        ("a text DEFAULT 'x,y', b int", "a text, b int"),
        ("a int[] DEFAULT ARRAY[1,2]", "a int[]"),
        ("a text = ')', b int default 1", "a text, b int"),
        ('"DEFAULT" int, "a = b" int', '"DEFAULT" int, "a = b" int'),
    ):
        schema = f'CREATE FUNCTION "f"({args}) RETURNS int LANGUAGE c;\n'
        script = derive(schema, "").script
        assert script.endswith(f'\n\nDROP FUNCTION "f"({dropped});\n'), script


def test_a_change_inside_a_literal_is_a_change(derive: Derive, real: Real) -> None:
    """White space in a literal, or a comment's mark, is the literal's own."""
    table = "CREATE TABLE lab_t (a TEXT DEFAULT 'x  y');\n"
    view = "CREATE VIEW lab_v AS SELECT 'p  q /* r */';\n"
    comment = "COMMENT ON TABLE lab_t IS 'one  two';\n"
    changed = "since 0.27.0; in-place changes to this kind are not derivable"
    remedy = "provide the migration in sql/next-data.sql"
    assert derive(
        real.prev + table + view,
        real.prev + table.replace("  ", " ") + view.replace("/* r */", "/* s */"),
    ) == refused(
        f"TABLE lab_t changed {changed} — {remedy}",
        f"VIEW lab_v changed {changed} — {remedy}",
    )
    one = comment.replace("  ", " ")
    assert derive(real.prev + comment, real.prev + one) == real.written(one.rstrip())


def test_names_that_differ_in_quoted_case_are_two_functions(
    derive: Derive, real: Real
) -> None:
    """PostgreSQL keeps a quoted name's case, and folds an unquoted one."""
    both = real.prev + a_function("a") + a_function("A", returns="TEXT")
    assert derive(both, both) == derive(real.prev, real.prev)
    assert derive(both, real.prev + a_function("a")) == real.written(
        'DROP FUNCTION "A"();'
    )
    unquoted = "CREATE FUNCTION {}(a {}) RETURNS int LANGUAGE c;"
    assert derive(
        unquoted.format("Lab_F", "INT"), unquoted.format("lab_f", "int")
    ) == real.written("CREATE OR REPLACE FUNCTION lab_f(a int) RETURNS int LANGUAGE c;")


def test_a_function_defined_twice_in_one_schema_is_refused(
    derive: Derive, real: Real
) -> None:
    """Neither body is picked: both statements are named, each to 200."""
    first = "CREATE FUNCTION \"a\"() RETURNS int LANGUAGE sql AS 'SELECT 1'"
    second = f"CREATE FUNCTION \"a\"() RETURNS int LANGUAGE sql AS '{'x' * 200}'"
    twice = f"{first};\n{second};\n"
    words = (
        f'FUNCTION "a"() is defined twice in one schema: {first!r} and {second[:200]!r}'
    )
    assert derive(real.prev, real.prev + twice) == stopped(words)
    words = (
        f'FUNCTION "a"() is defined twice in one schema: {second[:200]!r} and {first!r}'
    )
    assert derive(f"{second};\n{first};\n", real.new) == stopped(words)


def test_a_type_written_as_a_shell_and_a_definition_derives_nothing_against_itself(
    derive: Derive, real: Real
) -> None:
    """Pgrx writes a type twice: one key, and no function's refusal."""
    typ = real.prev + PAIR_SHELL + PAIR_OF_INTS
    assert derive(typ, typ) == derive(real.prev, real.prev)


def test_a_statement_written_twice_is_the_same_statement(
    derive: Derive, real: Real
) -> None:
    """A replayed or an opaque one, which the server runs twice."""
    one = real.prev + ANSWER_COMMENT + SEED_ROW
    twice = one + ANSWER_COMMENT + SEED_ROW
    assert derive(one, twice) == derive(real.prev, real.prev)
    assert derive(twice, one) == derive(real.prev, real.prev)


def test_a_schema_created_if_not_exists_is_dropped_by_its_name(
    derive: Derive, real: Real
) -> None:
    """Pgrx creates every schema IF NOT EXISTS, a comment after its `;`."""
    one, two = (f"CREATE SCHEMA IF NOT EXISTS {n}; /* lab::{n} */\n" for n in "ab")
    assert derive(real.prev + one, real.prev + one + two) == real.written(
        "CREATE SCHEMA IF NOT EXISTS b;"
    )
    assert derive(real.prev + one + two, real.prev + one) == real.written(
        "DROP SCHEMA b;"
    )


def test_a_name_ends_at_its_bracket_or_its_space(derive: Derive, real: Real) -> None:
    """A quoted name holds either, and a schema's name goes with it.

    A no-break space is a letter to PostgreSQL, so it is the name's.
    """
    tables = (
        'CREATE TABLE lab."a (b"(c INT);\nCREATE TABLE "a  b" (c INT);\n'
        "CREATE TABLE lab_t(c INT);\nCREATE TABLE lab_u\u00a0(c INT);\n"
    )
    assert derive(real.prev + tables, real.prev) == real.written(
        "DROP TABLE lab_u\u00a0;",
        "DROP TABLE lab_t;",
        'DROP TABLE "a  b";',
        'DROP TABLE lab."a (b";',
    )


def test_a_name_is_folded_outside_its_quotes() -> None:
    """As PostgreSQL folds it: the quoted part and all else stand."""
    assert upgrade_script.fold('TABLE Lab."A b"') == 'table lab."A b"'


def test_an_unquoted_name_is_one_in_any_case(derive: Derive, real: Real) -> None:
    """The one table, spelled again, is never dropped with its rows."""
    assert derive(
        f"{real.prev}CREATE TABLE Lab_T (a INT);\n",
        f"{real.prev}CREATE TABLE lab_t (a INT);\n",
    ) == refused(
        "TABLE lab_t changed since 0.27.0; in-place changes to this kind are"
        " not derivable — provide the migration in sql/next-data.sql"
    )


def test_a_begin_atomic_body_over_several_lines_is_one_statement(
    derive: Derive, real: Real
) -> None:
    """`BEGIN ATOMIC ... END` holds statements, and a CASE ends inside it.

    BEGIN alone, END alone and a CASE outside one hold none.
    """
    body = (
        "CREATE FUNCTION lab_f(a INT) RETURNS INT BEGIN /* one */ ATOMIC\n"
        "SELECT CASE WHEN a = 1 THEN 1 END;\n"
        "SELECT (CASE WHEN a = 1 THEN 1 END);\nSELECT 2;\nEND;"
    )
    created = body.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION")
    grant = "GRANT SELECT ON lab_t TO lab;"
    assert derive(real.prev, f"{real.prev}{body}\n{grant}\n") == real.written(
        created, grant
    )
    for word in ("begin", "atomic", "case", "end"):
        revoke = f"REVOKE ALL ON {word} FROM lab;"
        assert derive(real.prev, f"{real.prev}{revoke} {grant}") == real.written(
            revoke, grant
        )


def test_a_return_type_is_read_to_the_functions_language(
    derive: Derive, real: Real
) -> None:
    """A column named `language` is the return type's own."""
    args = {"name": "lab_extra", "args": "a INT"}
    was, now = (f"TABLE (language TEXT, {column} INT)" for column in "bc")
    assert derive(
        real.prev + a_function(**args, returns=was),
        real.prev + a_function(**args, returns=now),
    ) == real.written(
        'DROP FUNCTION "lab_extra"(a INT);', replaced(**args, returns=now)
    )


def test_a_comment_among_the_opening_words_is_white_space(
    derive: Derive, real: Real
) -> None:
    """The function is still replaced, and a lone `;` is no statement."""
    commented = "create -- one\n or replace /* two */ function/**/f() returns int;"
    assert derive(real.prev, f"{real.prev};\n{commented}") == real.written(
        "CREATE OR REPLACE FUNCTION f() returns int;"
    )


def test_an_opening_with_nothing_after_it_is_opaque(derive: Derive, real: Real) -> None:
    """Words alone name no object."""
    assert derive(real.prev, f"{real.prev}CREATE FUNCTION;\nGRANT;\n") == refused(
        "statement new since 0.27.0 and not derivable: 'CREATE FUNCTION'",
        "statement new since 0.27.0 and not derivable: 'GRANT'",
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


# The floor block is packaging, not schema (#1274).
#
# A previous release's shipped schema begins with it; the candidate,
# a package build, never does. Dropped from the previous schema as its
# one leading statement, refused anywhere else, in either schema.
def test_a_leading_block_derives_what_the_bare_pair_derives(
    derive: Derive, real: Real
) -> None:
    """The block changes nothing: the real oracle pair, and a delta."""
    for new in (real.new, real.new + a_function("lab_extra")):
        bare = derive(real.prev, new)
        assert bare.returncode == 0, bare.stderr
        assert derive(floor_block() + real.prev, new) == bare


@pytest.mark.parametrize(
    "prev",
    [
        pytest.param(
            lambda schema: schema + "\n" + floor_block(),
            id="after the generated schema",
        ),
        pytest.param(
            lambda schema: floor_block() + floor_block() + schema,
            id="two leading blocks",
        ),
        pytest.param(
            lambda schema: "-- a comment\n" + floor_block() + schema,
            id="after a leading comment",
        ),
        pytest.param(
            lambda schema: schema + "SELECT $pgrx_floor$ x $pgrx_floor$;\n",
            id="a function body quoted with the tag",
        ),
        pytest.param(
            lambda schema: "pgrx_floor;\n" + schema, id="the schema's first word"
        ),
    ],
)
def test_the_tag_anywhere_else_is_refused_by_name(
    prev: Callable[[str], str], real: Real, derive: Derive
) -> None:
    """A block that is not the one leading statement is never stripped.

    A row places the block in the real previous schema.
    """
    assert derive(prev(real.prev), real.new) == Derived(1, "", PREV_REFUSED, "")


@pytest.mark.parametrize(
    "prev",
    [
        pytest.param(lambda schema: schema, id="leading"),
        pytest.param(lambda schema: floor_block() + schema, id="both sides"),
    ],
)
def test_a_candidate_carrying_the_block_is_refused_not_diffed(
    prev: Callable[[str], str], real: Real, derive: Derive
) -> None:
    """The candidate is a package build; the block there is a defect.

    The candidate carries 0.28.1's block; a row's previous schema is
    the real one, bare or with its own.
    """
    new = floor_block("0.28.1") + real.new
    assert derive(prev(real.prev), new) == Derived(1, "", NEW_REFUSED, "")
