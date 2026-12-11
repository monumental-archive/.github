"""Refuse an advisory `ignore` in a repository's deny.toml (#1926).

An advisory decision is written once, in the canon's `security/vex/`,
and `audit:deny` hands cargo-deny's scan to `stele assert advisories`,
which judges each finding against those decisions on the exact
(advisory, package, version) triple. An `ignore` entry in a
repository's deny.toml is a second copy of a decision, keyed by the
advisory alone: it excuses the advisory at every version, and it is
the only exit cargo-deny offers, so it is the copy that drifts.

So `lint:deny` refuses every entry of `[advisories] ignore` that names
an advisory, a bare string or a table with `id`, one refusal each. An
entry keyed by `crate` is a yanked version: it names no advisory, so
no decision could stand for it, and it is not refused.

`refusals(config)` is none when the file keeps no advisory ignore; a
`findings.RefusedError` naming each one, or the one saying why the
file could not be read. belt/deny_lint.py calls it once per workspace
and writes each, then goes on to check the workspace's policy.
"""

from pathlib import Path

from belt import findings
from belt.decoded import UndecodableError, as_array, as_object, load_toml

# The file is named as the task passed it: `deny.toml` for the top
# workspace, `<dir>/deny.toml` for another (#2009).
MESSAGE = "an advisory ignore in {config}"
REMEDY = (
    "delete the entry: the decision is the canon's security/vex/ file",
    "for that advisory and package version, which audit:deny reads",
)


def advisories(config: dict[str, object]) -> list[str]:
    """Collect every ignore entry that names an advisory, in order.

    Returns:
        The advisory each entry names: a bare string, or a table's `id`.
        A `crate` table without an `id` names none. A `[advisories]`
        that is not a table, or an `ignore` that is not an array, is
        refused by `decoded`'s readers, naming which.

    """
    table = as_object(config.get("advisories", {}), "advisories")
    named: list[str] = []
    for item in as_array(table.get("ignore", []), "advisories.ignore"):
        advisory = item.get("id") if isinstance(item, dict) else item
        if isinstance(advisory, str):
            named.append(advisory)
    return named


def refusals(config: str) -> list[findings.RefusedError]:
    """Refuse every advisory ignore in the file.

    Returns:
        One refusal per advisory ignore, the advisory its subject, in
        order; the one naming the file when it could not be read; none
        when it keeps none.

    """
    source = Path(config)
    try:
        named = advisories(load_toml(source.read_bytes()))
    except UndecodableError as error:
        return [findings.RefusedError(str(error), subject=str(source))]
    return [
        findings.RefusedError(MESSAGE.format(config=source), REMEDY, subject=advisory)
        for advisory in named
    ]
