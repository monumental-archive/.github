"""Find the Rust suppressions clippy cannot see (#1857).

The org's rule is that every suppression is an `#[expect]`: an expect
errors once the lint it excuses stops firing, and an allow never does.
clippy's `allow_attributes` enforces the rule for OUTER attributes
only. Four forms compile past it, measured under the belt's own clippy
command:

- an inner attribute that allows, plain or under `cfg_attr`
  (`#![allow(…)]`, `#![cfg_attr(test, allow(…))]`), for any lint;
- an `allow` level in a manifest's `[lints.*]` or
  `[workspace.lints.*]` tables, string or table form. A `[lints.rust]`
  allow silences rustc's lint today, because `-D warnings` raises
  warn-level lints and leaves an allowed one alone; a `[lints.clippy]`
  allow loses to the belt's later `-D` flags today and would win the
  day the flag order changed. One rule for every tool's table;
- an expectation, inner or outer, plain or under `cfg_attr`, of a lint
  the org's ladder allows (#3215). An `#[expect]` sets the lint's level
  where it stands, whatever the command line says, so it stays
  fulfilled and silent when the ladder lets the lint go. The names are
  belt/clippy_ladder.py's own, `allowed`. This is a guard: no clippy
  setting reports an expectation of an allowed lint;
- an expectation that stands on a module or a crate (#3230), for any
  lint, plain or under `cfg_attr`: an inner one at the top of a file or
  of an inline module, an outer one whose item is a `mod`. One site
  fulfils it as well as a hundred do, so it hides each site added under
  it. This is a guard: no clippy setting bounds an expectation's scope.

`check` reads the tracked paths belt/rust_lint.py names (#1911): each
`Cargo.toml` is decoded with `tomllib` (through `decoded`, never
grepped), every other path is read as Rust source. It writes what it
finds, then the remedy, as findings, which the launcher reds (#2280),
and nothing when clean.
The sources are files in the working tree (`tracked.files`); a manifest
missing from it is not a build input and is passed over.

A crate-level allow or expect of a whole clippy GROUP is refused
alongside all of that, line by line, with its own message: the grep
`lint:rust` ran in its body until the body's line debt asked for it
here (#1857). Every path meets every check and every finding is said
(#2500).

A source's attributes are belt/rust_source.py's. An `expect(…)` of a
lint the ladder holds is legal on one item, a function or an `impl`
whose body opens with it included.
"""

import re
from pathlib import Path

from belt import clippy_ladder, findings
from belt.decoded import AbsentError, UndecodableError, is_object, text_file, toml_file
from belt.rust_source import Attribute, attributes

ALLOW = re.compile(r"\ballow\s*\(")
# An `expect(` and the list it opens: lint paths and a reason, so no
# bracket of its own.
EXPECT = re.compile(r"\bexpect\s*\((?P<listed>[^()]*)")
MANIFEST = "Cargo.toml"
# A crate-level allow or expect of a whole clippy group: line by line,
# the grep this replaced, and refused with its own message.
GROUPS = (
    "all|pedantic|nursery|cargo|restriction|style|complexity|perf"
    "|correctness|suspicious"
)
GROUP = re.compile(
    rf"^[^\S\n]*#!\[(allow|expect)\([^]\n]*clippy::({GROUPS})\b", re.MULTILINE
)
GROUP_MESSAGE = (
    "a group allow silences every level this task sets and the gate still goes green",
    "suppress one lint at the narrowest scope instead, with a reason:",
    '  #[expect(clippy::the_lint, reason = "why this code is right as written")]',
    "an expect fails once it stops being needed; an allow rots silently",
)
ON_ITEM = (
    "expect one lint on the one item it is for, with a reason true of that item:",
    '  #[expect(the_lint, reason = "why this code is right as written")]',
)
REMEDY = "a suppression clippy cannot see is not the org's exception mechanism"
REMEDY_DETAIL = (
    *ON_ITEM,
    "an expect fails once it stops being needed; an allow rots silently",
)
WIDE = "expectation on a module or a crate:"
WIDE_REMEDY = (
    *ON_ITEM,
    "on a module or a crate, one site fulfils it and each new one is hidden",
)
UNHELD = "expectation of a lint the org's clippy ladder does not hold:"
UNHELD_REMEDY = (
    "the ladder allows the lint, so the expectation excuses nothing: delete it"
)


def inner_allows(read: list[Attribute]) -> list[Attribute]:
    """Pick out every inner attribute that allows.

    Returns:
        Each `#![…]` whose attribute tree holds `allow(`.

    """
    return [each for each in read if each.inner and ALLOW.search(each.code)]


def wide_expectations(read: list[Attribute]) -> list[Attribute]:
    """Pick out every expectation that stands on a module or a crate.

    Returns:
        Each such attribute whose tree holds `expect(`.

    """
    return [each for each in read if each.module and EXPECT.search(each.code)]


def unheld_expectations(read: list[Attribute]) -> list[tuple[int, str]]:
    """Find every expectation of a lint the ladder allows.

    Returns:
        (line of the attribute, lint) for each one named.

    """
    allowed = clippy_ladder.allowed()
    found: list[tuple[int, str]] = []
    for each in read:
        for expect in EXPECT.finditer(each.code):
            listed: str = expect["listed"]
            lints = "".join(listed.split()).split(",")
            found += [(each.line, lint) for lint in lints if lint in allowed]
    return found


def manifest_allows(manifest: dict[str, object]) -> list[str]:
    """Find every `allow` level in a manifest's lint tables.

    Returns:
        `[table.tool] lint = "allow"` for each: `[lints.*]` first,
        then `[workspace.lints.*]`, each in document order. A
        tool table's lint is either a level string or a table whose
        `level` is one; `[lints] workspace = true` is no tool table.

    """
    found: list[str] = []
    workspace = manifest.get("workspace")
    tables = (
        ("lints", manifest.get("lints")),
        ("workspace.lints", workspace.get("lints") if is_object(workspace) else None),
    )
    for prefix, lints in tables:
        if not is_object(lints):
            continue
        for tool, entries in lints.items():
            if not is_object(entries):
                continue
            for lint, value in entries.items():
                level = value.get("level") if is_object(value) else value
                if level == "allow":
                    found.append(f'[{prefix}.{tool}] {lint} = "allow"')
    return found


def group_suppressed(path: Path) -> bool:
    """Say whether a source suppresses a whole clippy group crate-wide.

    Returns:
        True when a line opens `#![allow(` or `#![expect(` naming a
        group; False for a manifest.

    """
    if path.name == MANIFEST:
        return False
    text = path.read_bytes().decode(errors="replace")
    return GROUP.search(text) is not None


def check(names: list[str]) -> None:
    """Check the named paths and report what clippy cannot see.

    Every path is judged by every check, and every finding is said
    (#2500): a group suppression, or a file that cannot be decoded,
    hides nothing found in the others.
    """
    blanket = [name for name in names if group_suppressed(Path(name))]
    if blanket:
        findings.finding(
            "",
            " ".join(["crate-level suppression of a whole clippy group:", *blanket]),
            GROUP_MESSAGE,
        )
    allows: list[str] = []
    wide: list[str] = []
    unheld: list[str] = []
    for name in names:
        path = Path(name)
        try:
            if path.name == MANIFEST:
                allows += [f"{name}: {key}" for key in manifest_allows(toml_file(path))]
                continue
            read = attributes(text_file(path))
        except AbsentError:
            continue
        except UndecodableError as error:
            findings.finding(name, str(error))
            continue
        allows += [f"{name}:{each.line}: {each.said}" for each in inner_allows(read)]
        wide += [f"{name}:{each.line}: {each.said}" for each in wide_expectations(read)]
        unheld += [f"{name}:{line}: {lint}" for line, lint in unheld_expectations(read)]
    if allows:
        findings.finding(
            "", "suppression clippy's allow_attributes cannot see:", allows
        )
        findings.finding("", REMEDY, REMEDY_DETAIL)
    if wide:
        findings.finding("", WIDE, [*wide, *WIDE_REMEDY])
    if unheld:
        findings.finding("", UNHELD, [*unheld, UNHELD_REMEDY])
