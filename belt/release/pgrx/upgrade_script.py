"""Derive a pgrx extension's upgrade script from two generated schemas (#772).

`belt generate-pgrx-upgrade` downloads the previous release's
schema, builds the candidate's, and hands both here; this is the pure
part between them: two schemas in, one upgrade script or one refusal
out. It reads both as PostgreSQL's tokens (sql_tokens.py). It
understands pgrx's own regular, deterministic output, not arbitrary SQL,
and refuses anything it cannot soundly migrate, naming the statement.
The derivation's round-trip proof (ALTER EXTENSION UPDATE against a live
installation, catalog compared with a fresh install) is the authority
either way.

The derivation calls `write` in process, with the cycle's
sql/next-data.sql where there is one: the author's declaration that an
underivable change is handled there.
"""

import itertools
import re
import sys
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from belt import decoded, findings, workflow_command
from belt.release.pgrx import sql_tokens
from belt.release.pgrx.sql_tokens import Kind, Token

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path


# What a bracket is closed by. An SQL-standard function body, `BEGIN
# ATOMIC ... END`, holds whole statements and is one too, and so is a
# `CASE ... END` in it (`split_at`).
CLOSED_BY = {"(": ")", "[": "]"}

FUNCTIONS = ("create function", "create or replace function")
# Named object kinds: creatable when new, droppable by name when removed,
# and REFUSED when changed: an in-place change to one of these is not
# derivable from two schemas (it may need data-aware DDL), so it must be
# provided via sql/next-data.sql, visibly.
NAMED_KINDS = {
    "create type": "TYPE",
    "create schema": "SCHEMA",
    "create table": "TABLE",
    "create unlogged table": "TABLE",
    "create view": "VIEW",
    "create sequence": "SEQUENCE",
}
# Always safe to re-apply.
REPLAY = ("comment on", "grant", "revoke")

# The PostgreSQL floor block (#1274) is packaging, not schema: the build
# prepends it to every script that installs or updates to a release,
# AFTER `cargo pgrx package`, so a previous release's shipped schema
# begins with it and no package build (this derivation's candidate
# included) ever emits it. It is dropped from the previous schema
# before the diff, and only as the one leading statement: the tag is
# reserved, so anywhere else in either schema it is a refusal, never
# something stripped or diffed.
FLOOR_TAG = "pgrx_floor"
FLOOR_BLOCK = re.compile(r"\ADO \$pgrx_floor\$\n.*?\n\$pgrx_floor\$;\n+", re.DOTALL)

# The psql guard. It MUST be one line, and the constraint is documented
# rather than remembered: PostgreSQL, "Packaging Related Objects into an
# Extension" (doc/extend-extensions): the extension mechanism ignores
# lines beginning with \echo, which scripts use to throw an error when
# fed to psql rather than loaded via CREATE EXTENSION.
#
# Read precisely: the loader ignores lines BEGINNING WITH \echo. `\quit`
# does not begin with \echo, so on a line of its own the server parses it
# and fails, measured, not inferred:
#
#   ERROR:  syntax error at or near "\"
#   LINE 1: \quit
#
# That is what #794 did and why it was reverted (#792): splitting the
# guard satisfied lint:sql and broke the artifact, caught by the proof
# stage with no version spent. `\quit` therefore rides on the \echo line,
# and the whole guard is one line.
#
# So the line is shortened instead. The version leaves the prose (it is
# still in the filename and in the ALTER target the reader is about to
# type), leaving 58 fixed characters:
#
#   58 + len(ext) <= 80   =>   len(ext) <= 22
#
# Measured against the form below: lab_pg 64, postgis 65, timescaledb 69,
# edtf_postgres 71, pg_stat_statements 76. The longest name in common use
# keeps four columns of headroom.
#
# A PostgreSQL identifier may be 63 bytes, so 22 is a real ceiling and is
# asserted, not assumed: a longer name fails HERE, with the arithmetic,
# instead of emitting a file that either the linter or the server rejects.
GUARD = "\\echo Use ALTER EXTENSION {ext} UPDATE to load this file. \\quit"
GUARD_COLUMNS = 80


@dataclass(frozen=True)
class Release:
    """The extension and the two versions between which it upgrades."""

    ext: str
    prev_v: str
    new_v: str


@dataclass(frozen=True)
class Statement:
    """One statement of a schema: its class, its key, normalised and as run.

    The key is what names the statement across the two schemas. That of
    a function or a named object is its `name` as PostgreSQL folds it;
    any other statement's is itself, normalised.
    """

    kind: str
    key: str
    normal: str
    # What the upgrade runs to create it: a function's replaces.
    text: str
    # What DROP takes: `FUNCTION "f"(a INT)`, `TABLE foo`.
    name: str = ""
    # A function's text between its arguments and LANGUAGE. A change here
    # means CREATE OR REPLACE would be refused, so the function is
    # dropped and recreated.
    returns: str = ""


@dataclass
class Schema:
    """A schema's statements, indexed by what the diff asks of them."""

    funcs: dict[str, Statement] = field(default_factory=dict[str, Statement])
    named: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    other: set[str] = field(default_factory=set[str])
    order: list[Statement] = field(default_factory=list[Statement])


@dataclass
class Diff:
    """What the upgrade must do, and what it cannot derive."""

    drops: list[str] = field(default_factory=list[str])
    body: list[str] = field(default_factory=list[str])
    failures: list[str] = field(default_factory=list[str])


def split_at(tokens: Iterable[Token], *marks: str) -> list[list[Token]]:
    """Split tokens at each of the `marks` that stands outside every bracket.

    Returns:
        The pieces, the marks left out: one more than there are marks.

    """
    pieces: list[list[Token]] = [[]]
    closers: list[str] = []
    words: list[str] = []
    for token in tokens:
        if token.blank:
            pieces[-1].append(token)
            continue
        word = token.folded
        words.append(word)
        if closers and word == closers[-1]:
            closers.pop()
        if word in marks and not closers:
            pieces.append([])
        else:
            pieces[-1].append(token)
        if word in CLOSED_BY:
            closers.append(CLOSED_BY[word])
        elif words[-2:] == ["begin", "atomic"] or (word == "case" and "end" in closers):
            closers.append("end")
    return pieces


def spell(tokens: Iterable[Token]) -> str:
    """Spell normalised tokens.

    Returns:
        Their text, no space around it.

    """
    return "".join(token.text for token in tokens).strip(" ")


def split_statements(text: str) -> list[list[Token]]:
    """Split a schema at the semicolons that end its statements.

    The comments pgrx puts before a statement are not the statement, and
    a semicolon alone ends none.

    Returns:
        The statements, from their first word to before their semicolon.

    Raises:
        findings.RefusedError: the schema ends inside a statement.

    """
    *stmts, rest = (
        list(itertools.dropwhile(lambda token: token.blank, piece))
        for piece in split_at(sql_tokens.tokens(text), ";")
    )
    if rest:
        raise findings.RefusedError(
            f"unterminated statement in generated schema: {spell(rest)[:200]!r}"
        )
    return [stmt for stmt in stmts if stmt]


def norm(stmt: list[Token]) -> list[Token]:
    """Normalise a statement: no comments, one space for white space.

    Every other token stays as written, so two literals that differ are
    two statements. The first is one of them: a statement, and what is
    `past` its opening words, starts with a word.

    Returns:
        The statement as the diff compares it.

    """
    normal: list[Token] = []
    for token in stmt:
        if not token.blank:
            normal.append(token)
        elif not normal[-1].blank:
            normal.append(Token(Kind.SPACE, " "))
    return normal


def past(stmt: list[Token], opening: str) -> list[Token]:
    """Read past the words a statement opens with.

    Returns:
        The statement from the word after them; nothing when it opens
        with others, or holds no more.

    """
    words = opening.split()
    solid = [at for at, token in enumerate(stmt) if not token.blank]
    head, tail = solid[: len(words)], solid[len(words) :]
    if tail and [stmt[at].folded for at in head] == words:
        return stmt[tail[0] :]
    return []


def drop_sig(name: list[Token], args: list[Token]) -> str:
    """Spell the signature DROP FUNCTION takes: defaults stripped.

    Postgres ignores argument names in DROP FUNCTION but refuses defaults.

    Returns:
        `name(arg, arg, ...)`.

    """
    kept = [spell(split_at(arg, "default", "=")[0]) for arg in split_at(args, ",")]
    return f"{spell(name)}({', '.join(filter(None, kept))})"


def fold(name: str) -> str:
    """Fold a name as PostgreSQL does: what is unquoted, to lower case.

    Returns:
        The name two spellings of one object share.

    """
    return "".join(token.folded for token in sql_tokens.tokens(name))


def a_function(stmt: list[Token], rest: list[Token]) -> Statement:
    """Class a CREATE FUNCTION, `rest` being what follows those words.

    Returns:
        The statement, keyed by the signature DROP FUNCTION takes.

    Raises:
        findings.RefusedError: it has no argument list.

    """
    normal = spell(norm(stmt))
    parts = norm(rest)
    name = split_at(parts, "(")[0]
    listed = parts[len(name) :]
    if not listed:
        raise findings.RefusedError(f"no argument list in: {normal[:200]!r}")
    # From the parenthesis that opens the list to before its partner.
    args = split_at(listed, ")")[0]
    after = listed[len(args) + 1 :]
    signature = f"FUNCTION {drop_sig(name, args[1:])}"
    return Statement(
        "function",
        fold(signature),
        normal,
        f"CREATE OR REPLACE FUNCTION {spell(rest)};",
        signature,
        spell(split_at(after, "language")[0]),
    )


def classify(stmt: list[Token]) -> Statement:
    """Class one statement: function, named object, replayable or opaque.

    Everything that is not a function, a named object or a replay
    (extension_sql! blocks, ALTER, INSERT, DO, operator machinery,
    aggregates, casts, ...) is opaque: fine while identical across
    versions (the previous install already ran it), underivable when it
    appears, changes or disappears.

    Returns:
        The statement, classed and keyed. A function whose argument list
        cannot be read is `a_function`'s refusal.

    Raises:
        findings.RefusedError: a named object's name cannot be read.

    """
    for opening in FUNCTIONS:
        if rest := past(stmt, opening):
            return a_function(stmt, rest)
    normal = spell(norm(stmt))
    text = f"{spell(stmt)};"
    for opening, kind in NAMED_KINDS.items():
        if rest := past(stmt, opening):
            # pgrx creates its schemas IF NOT EXISTS.
            named = past(rest, "if not exists") or rest
            name = spell(
                itertools.takewhile(
                    lambda token: not token.blank and token.text != "(", named
                )
            )
            if not name:
                raise findings.RefusedError(f"cannot name {kind} in: {normal[:200]!r}")
            name = f"{kind} {name}"
            return Statement("named", fold(name), normal, text, name)
    kind = "replay" if any(past(stmt, opening) for opening in REPLAY) else "opaque"
    return Statement(kind, normal, normal, text)


def index(stmts: list[list[Token]]) -> Schema:
    """Index a schema's statements by class.

    Returns:
        The schema.

    Raises:
        findings.RefusedError: it defines one function twice.

    """
    schema = Schema()
    for one in map(classify, stmts):
        schema.order.append(one)
        if one.kind == "function":
            first = schema.funcs.setdefault(one.key, one)
            if first is not one:
                raise findings.RefusedError(
                    f"{one.name} is defined twice in one schema:"
                    f" {first.normal[:200]!r} and {one.normal[:200]!r}"
                )
        elif one.kind == "named":
            schema.named.setdefault(one.key, []).append(one.normal)
        else:
            schema.other.add(one.key)
    return schema


def drops(prev: Schema, new: Schema, release: Release, diff: Diff) -> None:
    """Drop what the new schema no longer has.

    In reverse creation order of the previous schema: the closest thing
    to a correct destroy order two schemas can offer. Anything it gets
    wrong fails the round-trip proof, red on the Release PR.
    """
    seen: set[str] = set()
    for one in prev.order:
        if one.kind == "function" and one.key not in new.funcs:
            diff.drops.append(f"DROP {one.name};")
        elif one.kind == "named" and one.key not in new.named and one.key not in seen:
            seen.add(one.key)
            diff.drops.append(f"DROP {one.name};")
        elif one.kind == "opaque" and one.key not in new.other:
            diff.failures.append(
                f"statement removed since {release.prev_v} and not derivable:"
                f" {one.normal[:160]!r}"
            )
    diff.drops.reverse()


def function(one: Statement, prev: Schema, diff: Diff) -> None:
    """Create or replace a function new or changed since the previous schema."""
    was = prev.funcs.get(one.key)
    if was and was.normal == one.normal:
        return
    if was and was.returns != one.returns:
        diff.body.append(f"DROP {one.name};")
    diff.body.append(one.text)


def creates(prev: Schema, new: Schema, release: Release, diff: Diff) -> None:
    """Create what is new, replace what changed, and name what is underivable."""
    for one in new.order:
        if one.kind == "function":
            function(one, prev, diff)
        elif one.kind == "named":
            if one.key not in prev.named:
                diff.body.append(one.text)
            elif prev.named[one.key] != new.named[one.key]:
                diff.failures.append(
                    f"{one.name} changed since {release.prev_v}; in-place changes"
                    " to this kind are not derivable — provide the migration"
                    " in sql/next-data.sql"
                )
        elif one.key in prev.other:
            continue
        elif one.kind == "replay":
            diff.body.append(one.text)
        else:
            diff.failures.append(
                f"statement new since {release.prev_v} and not derivable:"
                f" {one.normal[:160]!r}"
            )


def schemas(prev_text: str, new_text: str, release: Release) -> tuple[Schema, Schema]:
    """Read both schemas, the previous one's floor block dropped.

    Returns:
        The previous schema and the candidate's.

    Raises:
        findings.RefusedError: either schema carries the reserved floor tag where
            no floor block may be.

    """
    floor = FLOOR_BLOCK.match(prev_text)
    if FLOOR_TAG in prev_text[floor.end() if floor else 0 :]:
        raise findings.RefusedError(
            f"previous schema {release.ext}--{release.prev_v}.sql uses the reserved"
            f" ${FLOOR_TAG}$ tag other than as its one leading floor block"
        )
    if FLOOR_TAG in new_text:
        raise findings.RefusedError(
            f"candidate schema {release.ext}--{release.new_v}.sql carries the"
            f" reserved ${FLOOR_TAG}$ tag; the floor block is packaging, never schema"
        )
    prev = split_statements(prev_text)
    return index(prev[1:] if floor else prev), index(split_statements(new_text))


def guard(ext: str) -> str:
    """Spell the one-line psql guard, held to the column rule.

    Returns:
        The guard line.

    Raises:
        findings.RefusedError: the extension's name makes it longer than the rule.

    """
    fixed = len(GUARD.format(ext=""))
    if fixed + len(ext) > GUARD_COLUMNS:
        raise findings.RefusedError(
            f"the psql guard would exceed {GUARD_COLUMNS} columns: "
            f"{fixed} + len('{ext}') = {fixed + len(ext)} > {GUARD_COLUMNS}. "
            "The guard must stay one line (only \\echo lines are ignored by the "
            "extension loader), so shorten the extension name or re-shape the "
            "guard in this script."
        )
    return GUARD.format(ext=ext)


def render(release: Release, diff: Diff, data: str) -> str:
    """Write the upgrade script: the guard, the header, then the change.

    Returns:
        The script's text.

    """
    lines = [
        guard(release.ext),
        "",
        # The provenance line every shipped script carries, kept as
        # shipped: tests/testdata/release holds a real one byte for byte.
        (
            f"-- Derived by release/generate-pgrx-upgrade.sh: {release.prev_v}"
            f" -> {release.new_v}."
        ),
        "-- DO NOT EDIT. Regenerated on every Release-PR refresh from the",
        (
            f"-- published v{release.prev_v} schema and the v{release.new_v} build,"
            " and proven by"
        ),
        "-- ALTER EXTENSION UPDATE against a live installation before commit.",
        "",
    ]
    if not diff.drops and not diff.body and not data:
        lines.extend((
            f"-- No schema change between {release.prev_v} and {release.new_v}: this",
            "-- release alters only the compiled library.",
        ))
    else:
        lines.extend(diff.drops)
        if diff.drops and diff.body:
            lines.append("")
        lines.extend(diff.body)
        if data:
            lines.extend((
                "",
                "-- Authored data migration for this cycle (sql/next-data.sql):",
                data,
            ))
    return "\n".join(lines) + "\n"


def derive(prev_text: str, new_text: str, release: Release) -> Diff:
    """Diff the two schemas into the upgrade's drops and body.

    Returns:
        The diff, with what it could not derive named in its failures.

    """
    prev, new = schemas(prev_text, new_text, release)
    diff = Diff()
    drops(prev, new, release, diff)
    creates(prev, new, release, diff)
    return diff


def underived(release: Release) -> str:
    """Say which upgrade a refusal leaves underived.

    Returns:
        The line each of the derivation's refusals carries.

    """
    return (
        f"no upgrade script derived for {release.ext} {release.prev_v} ->"
        f" {release.new_v}"
    )


def accept(diff: Diff, release: Release, *, declared: bool) -> None:
    """Judge what the diff could not derive.

    Without a sql/next-data.sql each is a refusal; with one, each is a
    warning that the fragment is assumed to handle it.

    Raises:
        ExceptionGroup: one refusal per underivable change, in order,
            each naming the extension and the upgrade it leaves
            underived.

    """
    if diff.failures and not declared:
        raise ExceptionGroup(
            "changes the generator cannot derive",
            [
                findings.RefusedError(
                    failure, [underived(release)], subject=release.ext, annotate=True
                )
                for failure in diff.failures
            ],
        )
    for failure in diff.failures:
        workflow_command.warning(
            f"{release.ext}: {failure} — assuming sql/next-data.sql handles it;"
            " the round-trip proof decides",
            stream=sys.stderr,
        )


def write(
    release: Release, prev: Path, new: Path, out: Path, data: Path | None
) -> None:
    """Derive the upgrade script from the two schemas and write it to `out`.

    Underivable changes end it, unless `data` is the author's
    sql/next-data.sql: the explicit declaration that what the generator
    cannot derive is handled there. The declaration is not trusted: the
    round-trip proof compares the upgraded catalog against a fresh
    install either way, so a fragment that does not close the gap still
    fails the Release PR. The changes it cannot derive are `accept`'s
    group of refusals.

    Raises:
        findings.RefusedError: a schema the generator cannot read or a
            guard it cannot write, its words with the upgrade it leaves
            underived, which only this release knows.

    """
    prev_text = decoded.text_file(prev)
    new_text = decoded.text_file(new)
    fragment = decoded.text_file(data).strip() if data else ""
    try:
        diff = derive(prev_text, new_text, release)
        # A group of refusals passes this catch: each already says it.
        accept(diff, release, declared=data is not None)
        text = render(release, diff, fragment)
    except findings.RefusedError as refused:
        raise findings.RefusedError(str(refused), [underived(release)]) from refused
    out.write_text(text)
